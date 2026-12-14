import { createApp } from "vue";
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/500.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import App from "./App.vue";
import "./styles.css";

// ① 应用只挂载一次，聊天状态由独立的 composable 管理。
createApp(App).mount("#app");
