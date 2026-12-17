"""资料检索 Agent 的 Tavily 工具，每个成员实例持有独立调用预算。"""

import asyncio
import json
import logging
import socket
from datetime import datetime
from email.utils import parsedate_to_datetime
from ipaddress import ip_address
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from agentscope.mcp import HttpMCPConfig, MCPClient
from agentscope.message import TextBlock, ToolResultState
from pydantic import SecretStr

logger = logging.getLogger(__name__)
TAVILY_URL = 'https://mcp.tavily.com/mcp/'
TAVILY_TOOLS = ('tavily_search', 'tavily_extract')
TOOL_TIMEOUT = 15
SEARCH_LIMIT = 2
SEARCH_RESULTS = 5
PAGE_LIMIT = 3
PAGE_CONTENT_LIMIT = 4500
SOURCE_SNIPPET_LIMIT = 280


def _public_ip(value: str) -> bool:
    address = ip_address(value)
    address = getattr(address, 'ipv4_mapped', None) or address
    return address.is_global and not address.is_multicast


def _public_http_host(url: str) -> str | None:
    # ① 在网络查询前排除含凭据、异常端口或可歧义解析的 URL。
    if len(url) > 2048 or any(char.isspace() or ord(char) < 32 or char == '\\' for char in url):
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').rstrip('.')
        if (parts.scheme not in {'http', 'https'} or not host or parts.username is not None
                or parts.port not in (None, 80, 443) or '%' in parts.netloc):
            return None
        try:
            return host if _public_ip(host) else None
        except ValueError:
            host = host.encode('idna').decode('ascii')
            if '.' in host and not host.endswith(('.localhost', '.local', '.internal', '.home.arpa')):
                return host
    except ValueError:
        return None
    return None


async def _is_public_url(url: str) -> bool:
    host = _public_http_host(url)
    if host is None:
        return False
    # ② 解析域名的全部地址，过滤解析到本机或内网的输入，再把链接交给 Tavily。
    try:
        async with asyncio.timeout(3):
            addresses = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(addresses) and all(_public_ip(info[4][0]) for info in addresses)
    except (OSError, TimeoutError, ValueError):
        return False


def _result_rows(response: dict, field: str) -> list[dict]:
    rows = response.get(field)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _text(row: dict, field: str, limit: int) -> str:
    value = row.get(field)
    return value.strip()[:limit] if isinstance(value, str) else ''


def _source_key(url: str, host: str) -> tuple[str, str, int | None, str, str]:
    parts = urlsplit(url)
    default_port = 443 if parts.scheme == 'https' else 80
    # ① 归一化来源匹配键；保留路径和查询参数，原始链接仍用于跳转。
    return parts.scheme, host, None if parts.port == default_port else parts.port, parts.path or '/', parts.query


def _published_date(row: dict) -> str | None:
    value = _text(row, 'published_date', 80)
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        try:
            return parsedate_to_datetime(value).date().isoformat()
        except (ValueError, OverflowError):
            return None


class ResearchSources:
    """按首次命中的顺序保存当前轮次可展示的网页。"""

    def __init__(self):
        self._pages = {}

    def add(self, key, url, title, snippet, row, *, extracted=False):
        # ② 同一 URL 从搜索结果升级为已读取；并行搜索回包不会覆盖已读状态。
        source = self._pages.setdefault(key, {
            'url': url, 'domain': key[1], 'title': '', 'snippet': '', 'status': 'search_result',
        })
        source['title'] = source['title'] or title
        source['snippet'] = source['snippet'] or ' '.join(snippet.split())[:SOURCE_SNIPPET_LIMIT]
        if extracted:
            source['status'] = 'extracted'
        if not source.get('published_at') and (date := _published_date(row)):
            source['published_at'] = date

    def snapshot(self) -> list[dict]:
        return [source.copy() for source in self._pages.values()]


class ResearchTools:
    def __init__(self, key: SecretStr, sources: ResearchSources | None = None):
        # ① 密钥只用于官方服务的 Authorization 请求头。连接在首次工具调用时建立。
        self._client = MCPClient(
            name='tavily',
            is_stateful=False,
            stream_progress=False,
            enable_tools=list(TAVILY_TOOLS),
            mcp_config=HttpMCPConfig(
                url=TAVILY_URL,
                headers={'Authorization': f'Bearer {key.get_secret_value()}'},
                timeout=TOOL_TIMEOUT,
            ),
        )
        self._searches_left = SEARCH_LIMIT
        self._pages_left = PAGE_LIMIT
        self._sources = sources

    async def _call(self, name: Literal['tavily_search', 'tavily_extract'], **arguments) -> dict:
        start = monotonic()
        try:
            # ② 框架管理每次 MCP 连接的回收。取消信号继续向上抛出。
            async with asyncio.timeout(TOOL_TIMEOUT):
                tool = await self._client.get_tool(name)
                chunk = await tool.call(**arguments)
                if chunk.state != ToolResultState.ERROR:
                    for block in chunk.content:
                        if not isinstance(block, TextBlock):
                            continue
                        try:
                            response = json.loads(block.text)
                        except ValueError:
                            continue
                        if isinstance(response, dict) and isinstance(response.get('results'), list):
                            logger.info('Tavily 调用成功，工具=%s，耗时=%.2fs', name, monotonic() - start)
                            return response
                error = 'Tavily 未返回可用结果，可能遇到鉴权、额度或服务异常。'
        except TimeoutError:
            error = 'Tavily 调用超时，请稍后重试。'
        except Exception as exc:
            # ③ 远端错误和请求参数可能含敏感信息，日志只记录稳定的工具名和异常类型。
            logger.info('Tavily 请求异常，工具=%s，类型=%s', name, type(exc).__name__)
            error = 'Tavily 连接或鉴权失败，请检查服务端配置后重试。'
        logger.info('Tavily 调用失败，工具=%s，耗时=%.2fs', name, monotonic() - start)
        return {'error': error}

    async def web_search(
        self, query: str, include_domains: list[str] | None = None,
        time_range: Literal['day', 'week', 'month', 'year'] | None = None,
    ) -> str:
        """搜索公开网页。query 是简洁关键词，include_domains 可指定站点域名，time_range 可限制时间范围。"""
        query = query.strip()
        if not query or len(query) > 400:
            return '请提供 1 至 400 字符的搜索关键词。'
        if self._searches_left == 0:
            return '本轮已达到 2 次网页搜索上限，请使用已有来源。'

        # ① 在等待网络前预扣本轮额度，避免模型并行发起调用时越过上限。
        self._searches_left -= 1
        options = {}
        if include_domains:
            options['include_domains'] = [domain[:253] for domain in include_domains[:5]]
        if time_range:
            options['time_range'] = time_range
        if self._sources is not None:
            options['include_published_date'] = True
        response = await self._call(
            'tavily_search', query=query, search_depth='basic', max_results=SEARCH_RESULTS, **options,
        )
        if 'error' in response:
            return response['error']

        # ② 只保留可引用的候选和摘要，按链接去重并限制上下文占用。
        results = {}
        for row in _result_rows(response, 'results'):
            url = row.get('url')
            if not isinstance(url, str) or not (host := _public_http_host(url)):
                continue
            key = _source_key(url, host)
            if key in results:
                continue
            title, snippet = _text(row, 'title', 250), _text(row, 'content', 800)
            results[key] = {'url': url, 'title': title, 'snippet': snippet}
            if self._sources is not None:
                self._sources.add(key, url, title, snippet, row)
            if len(results) == SEARCH_RESULTS:
                break
        if not results:
            return '未找到可用的网页搜索结果。'
        return json.dumps({'candidates': list(results.values())}, ensure_ascii=False)

    async def web_extract(self, urls: list[str]) -> str:
        """提取指定公开 http(s) 链接的网页正文。每轮最多读取三个页面。"""
        candidates = list(dict.fromkeys(url.strip() for url in urls))
        if not candidates:
            return '请提供至少一个公开网页链接。'
        if len(candidates) > self._pages_left:
            return f'本轮还可读取 {self._pages_left} 个网页，请缩减链接数量或使用已有资料。'

        # ① 网络校验前预留额度，校验失败的链接归还额度并返回逐页状态。
        self._pages_left -= len(candidates)
        checked = await asyncio.gather(*(_is_public_url(url) for url in candidates))
        accepted = {}
        for url, valid in zip(candidates, checked):
            if valid and (host := _public_http_host(url)):
                accepted.setdefault(_source_key(url, host), url)
        self._pages_left += len(candidates) - len(accepted)
        failures = [
            {'index': index, 'status': 'rejected', 'reason': '链接无效或无法确认为公开网页'}
            for index, valid in enumerate(checked, start=1) if not valid
        ]
        if not accepted:
            return json.dumps({'pages': failures}, ensure_ascii=False)

        response = await self._call('tavily_extract', urls=list(accepted.values()), format='markdown')
        if 'error' in response:
            return json.dumps({'error': response['error'], 'pages': failures}, ensure_ascii=False)

        # ② 只关联本次请求的链接，不把站点的失败详情或任意返回字段传给模型。
        pages = {}
        for row in _result_rows(response, 'results'):
            url = row.get('url')
            if not isinstance(url, str) or not (host := _public_http_host(url)):
                continue
            key = _source_key(url, host)
            if key not in accepted or not (body := _text(row, 'raw_content', PAGE_CONTENT_LIMIT + 1)):
                continue
            title = _text(row, 'title', 250)
            original = accepted[key]
            pages[original] = {
                'url': original, 'status': 'ok', 'title': title,
                'content': body[:PAGE_CONTENT_LIMIT], 'truncated': len(body) > PAGE_CONTENT_LIMIT,
            }
            if self._sources is not None:
                self._sources.add(key, original, title, body, row, extracted=True)
        return json.dumps({'pages': [
            pages.get(url, {'url': url, 'status': 'failed', 'reason': 'Tavily 未能提取该网页正文'})
            for url in accepted.values()
        ] + failures}, ensure_ascii=False)
