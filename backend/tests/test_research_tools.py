"""验证资料检索工具的预算、结果和链接校验，使用模拟 MCP。"""

import asyncio
import json
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agentscope.message import TextBlock, ToolResultState
from pydantic import SecretStr

from backend.app.api.Agent.ResearchTools import ResearchSources, ResearchTools, _is_public_url


class ResearchToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tools = ResearchTools(SecretStr('test-key'))

    async def test_search_limits_concurrent_calls_and_deduplicates_sources(self):
        hit = {'url': 'https://example.com/a', 'title': 'Page', 'content': 'x' * 1000}
        with patch.object(self.tools, '_call', new=AsyncMock(return_value={'results': [hit, hit]})) as call:
            results = await asyncio.gather(*(self.tools.web_search('example') for _ in range(3)))

        self.assertEqual(call.await_count, 2)
        self.assertIn('上限', results[2])
        candidates = json.loads(results[0])['candidates']
        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(candidates[0]['snippet']), 800)

    async def test_sources_merge_search_extract_and_repeat_hits_in_first_seen_order(self):
        sources = ResearchSources()
        tools = ResearchTools(SecretStr('test-key'), sources)
        first = 'https://EXAMPLE.com:443/article?version=1#section'
        second = 'https://example.com/article?version=2'
        third = 'https://example.org'
        responses = [
            {'results': [
                {'url': first, 'title': 'Article', 'content': 'snippet', 'published_date': '2026-12-15T09:00:00Z'},
                {'url': 'http://127.0.0.1/', 'title': 'Private'},
                {'url': second, 'title': 'Other version', 'published_date': 'invalid'},
            ]},
            {'results': [
                {'url': 'https://example.com/article?version=1', 'raw_content': 'full text'},
                {'url': 'https://example.org/', 'raw_content': 'direct read'},
            ]},
            {'results': [{'url': 'https://example.com/article?version=1', 'title': 'Duplicate'}]},
        ]
        with (
            patch.object(tools, '_call', new=AsyncMock(side_effect=responses)) as call,
            patch('backend.app.api.Agent.ResearchTools._is_public_url', new=AsyncMock(return_value=True)),
        ):
            await tools.web_search('example')
            await tools.web_extract([first, second, third])
            await tools.web_search('example again')

        self.assertTrue(call.await_args_list[0].kwargs['include_published_date'])
        pages = sources.snapshot()
        self.assertEqual([page['url'] for page in pages], [first, second, third])
        self.assertEqual([page['status'] for page in pages], ['extracted', 'search_result', 'extracted'])
        self.assertEqual(pages[0]['snippet'], 'snippet')
        self.assertEqual(pages[0]['published_at'], '2026-12-15')
        self.assertNotIn('published_at', pages[1])

    async def test_extract_keeps_partial_results_and_sends_only_accepted_urls(self):
        valid = 'https://example.com/one'
        missing = 'https://example.com/two'
        private = 'http://user:pass@127.0.0.1/'
        result = {'results': [{'url': valid, 'raw_content': 'body' * 2000}]}
        with (
            patch('backend.app.api.Agent.ResearchTools._is_public_url', side_effect=[True, False, True]),
            patch.object(self.tools, '_call', new=AsyncMock(return_value=result)) as call,
        ):
            raw = await self.tools.web_extract([valid, private, missing, valid])

        call.assert_awaited_once_with('tavily_extract', urls=[valid, missing], format='markdown')
        pages = json.loads(raw)['pages']
        self.assertEqual([page['status'] for page in pages], ['ok', 'failed', 'rejected'])
        self.assertEqual(len(pages[0]['content']), 4500)
        self.assertTrue(pages[0]['truncated'])
        self.assertNotIn('user:pass', raw)
        self.assertIn('还可读取 1 个网页', await self.tools.web_extract([valid, missing]))

    async def test_url_validation_rejects_nonpublic_literals_and_mixed_dns(self):
        loop = asyncio.get_running_loop()
        addresses = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('::1', 0, 0, 0)),
        ]
        with patch.object(loop, 'getaddrinfo', new=AsyncMock(return_value=addresses)) as resolve:
            for url in ['file:///local', 'https://user:pass@example.com/', 'http://[::ffff:127.0.0.1]/',
                        'http://127.0.0.1/', 'http://224.0.0.1/', 'http://localhost/']:
                self.assertFalse(await _is_public_url(url))
            resolve.assert_not_awaited()
            self.assertFalse(await _is_public_url('https://example.com/'))

    async def test_mcp_failure_is_redacted_and_cancellation_propagates(self):
        chunk = SimpleNamespace(state=ToolResultState.ERROR, content=[TextBlock(text='private detail')])
        tool = SimpleNamespace(call=AsyncMock(side_effect=[chunk, asyncio.CancelledError()]))
        with patch.object(type(self.tools._client), 'get_tool', new=AsyncMock(return_value=tool)):
            result = await self.tools.web_search('first')
            self.assertIn('未返回可用结果', result)
            self.assertNotIn('private detail', result)
            with self.assertRaises(asyncio.CancelledError):
                await self.tools.web_search('second')
