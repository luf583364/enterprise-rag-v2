import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import AppSelect from "./components/ui/AppSelect.vue";
import { router } from "./router";
import { initializeColorTheme } from "./composables/useColorTheme";
import "./styles/tokens.css";
import "./styles/themes.css";

initializeColorTheme();
createApp(App).component("AppSelect", AppSelect).use(createPinia()).use(router).mount("#app");
