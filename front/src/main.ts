import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/index.css'
import { install as VueMonacoEditorPlugin } from '@guolao/vue-monaco-editor'

const app = createApp(App)
app.use(router)
app.use(VueMonacoEditorPlugin, {
  paths: {
    vs: '/monaco-editor/min/vs',
  },
})
app.mount('#app')