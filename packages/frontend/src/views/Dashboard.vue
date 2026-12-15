<template>
  <div class="flex h-screen w-screen overflow-hidden bg-slate-950 text-slate-200 font-sans selection:bg-indigo-500/30">
    <aside class="w-[300px] shrink-0 flex flex-col border-r border-slate-800/50 bg-slate-900/30 backdrop-blur-sm relative z-20">
      <Sidebar />
    </aside>

    <main class="flex-1 min-w-0 flex flex-col bg-slate-950/50 relative z-10">
      <div class="flex items-center gap-2 px-4 py-2 border-b border-slate-800/60 bg-slate-900/40 shrink-0">
        <button
          v-for="tab in mainTabs"
          :key="tab.key"
          class="px-3 py-1.5 rounded-lg text-xs font-medium transition-colors border"
          :class="activeMainTab === tab.key
            ? 'bg-indigo-600/20 text-indigo-300 border-indigo-500/40'
            : 'text-slate-400 hover:text-slate-200 border-transparent hover:bg-slate-800/60'"
          @click="activeMainTab = tab.key"
        >
          {{ tab.label }}
        </button>
        <button
          class="ml-auto flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors border"
          :class="logOpen
            ? 'bg-slate-800/80 text-slate-200 border-slate-600/60'
            : 'text-slate-400 hover:text-slate-200 border-transparent hover:bg-slate-800/60'"
          :title="logOpen ? '收起日志' : '展开日志'"
          @click="toggleLog"
        >
          <el-icon><Document /></el-icon>
          实时日志
          <span class="text-[10px] font-mono text-slate-500">{{ store.logs.length }}</span>
        </button>
      </div>
      <div class="flex-1 min-h-0 overflow-hidden">
        <EmailPanel v-show="activeMainTab === 'emails'" />
        <TokenPanel v-show="activeMainTab === 'tokens'" />
      </div>
    </main>

    <aside
      v-if="logOpen"
      class="w-[380px] shrink-0 flex flex-col border-l border-slate-800/50 bg-slate-900/30 backdrop-blur-sm relative z-20"
    >
      <LogViewer />
    </aside>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { Document } from '@element-plus/icons-vue'
import Sidebar from '../components/Sidebar.vue'
import LogViewer from '../components/LogViewer.vue'
import TokenPanel from '../components/TokenPanel.vue'
import EmailPanel from '../components/EmailPanel.vue'
import { useAppStore } from '../stores/app'

const store = useAppStore()

const mainTabs = [
  { key: 'emails', label: '邮箱池' },
  { key: 'tokens', label: '账号 Token' },
] as const
type MainTabKey = (typeof mainTabs)[number]['key']

const storedTab = localStorage.getItem('main_tab')
const activeMainTab = ref<MainTabKey>(storedTab === 'tokens' ? 'tokens' : 'emails')
const logOpen = ref(localStorage.getItem('log_panel_open') === '1')

watch(activeMainTab, (v) => localStorage.setItem('main_tab', v))
watch(logOpen, (v) => localStorage.setItem('log_panel_open', v ? '1' : '0'))

function toggleLog() {
  logOpen.value = !logOpen.value
}
</script>
