<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="1120px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div
      v-if="unitHeader"
      class="space-y-4"
    >
      <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ filesLabels.strategyUnit || 'Unit' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ unitHeader.name }}
          </div>
          <div class="text-xs text-slate-400">
            {{ unitHeader.subtitle }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ filesLabels.instanceStatus || 'Status' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ unitHeader.statusText }}
          </div>
          <div class="text-xs text-slate-400">
            {{ unitHeader.instanceId || unitHeader.noInstanceText || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ filesLabels.logDir || 'Log Dir' }}
          </div>
          <div class="mt-1 break-all font-mono text-xs text-slate-700">
            {{ runtimeInfo?.log_dir || '-' }}
          </div>
        </div>
      </div>

      <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div class="text-sm font-medium text-slate-700">
              {{ filesLabels.runtimeDir || 'Runtime Dir' }}
            </div>
            <div class="font-mono text-xs text-slate-500">
              {{ runtimeInfo?.runtime_dir || '-' }}
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <el-select
              v-model="selectedFile"
              class="w-72"
              :placeholder="filesLabels.selectFile || 'Select file'"
              :loading="loadingInfo"
              @change="loadSelectedFile"
            >
              <el-option
                v-for="file in runtimeInfo?.files || []"
                :key="file.relative_path"
                :label="fileLabel(file)"
                :value="file.relative_path"
              />
            </el-select>
            <el-select
              v-model="tailLines"
              class="w-28"
              @change="loadSelectedFile"
            >
              <el-option
                :label="filesLabels.allLines || 'All'"
                :value="0"
              />
              <el-option
                :label="filesLabels.lines200 || '200'"
                :value="200"
              />
              <el-option
                :label="filesLabels.lines500 || '500'"
                :value="500"
              />
              <el-option
                :label="filesLabels.lines1000 || '1000'"
                :value="1000"
              />
            </el-select>
            <el-button
              :loading="loadingInfo || loadingContent"
              @click="refreshAll"
            >
              {{ filesLabels.refresh || 'Refresh' }}
            </el-button>
            <el-button
              v-if="allowOpenDirectory"
              type="primary"
              :loading="openingDir"
              @click="openDirectory"
            >
              {{ filesLabels.openUnit || 'Open' }}
            </el-button>
          </div>
        </div>

        <div class="mb-3 flex flex-wrap gap-2">
          <el-tag
            v-for="file in runtimeInfo?.files || []"
            :key="file.relative_path"
            :type="selectedFile === file.relative_path ? 'primary' : 'info'"
            effect="plain"
            class="cursor-pointer"
            @click="selectFile(file.relative_path)"
          >
            {{ file.relative_path }}
          </el-tag>
        </div>

        <div class="rounded-lg border border-slate-200 bg-slate-950 text-slate-100">
          <div class="border-b border-slate-800 px-4 py-2 font-mono text-xs text-slate-400">
            {{ selectedFile || filesLabels.noFileSelected || '-' }}
          </div>
          <div class="max-h-[520px] overflow-auto">
            <div
              v-if="loadingContent"
              class="px-4 py-6 text-center text-sm text-slate-400"
            >
              Loading...
            </div>
            <div
              v-else-if="contentError"
              class="px-4 py-6 text-sm text-rose-300"
            >
              {{ contentError }}
            </div>
            <div
              v-else-if="!selectedFile"
              class="px-4 py-6 text-sm text-slate-400"
            >
              {{ filesLabels.selectFilePrompt || 'Select a file' }}
            </div>
            <pre
              v-else
              class="m-0 whitespace-pre-wrap break-words px-4 py-4 font-mono text-xs leading-6"
            >{{ fileContent }}</pre>
          </div>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import type { UnitRuntimeFileEntry, UnitRuntimeFilesData } from '../core/types'

interface UnitRuntimeHeader {
  id: string
  name: string
  subtitle: string
  statusText: string
  instanceId?: string | null
  noInstanceText?: string
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    mode?: string
    title?: string
    unitHeader: UnitRuntimeHeader | null
    allowOpenDirectory?: boolean
    filesLabels?: Record<string, string>
    loadRuntimeInfo: () => Promise<UnitRuntimeFilesData>
    loadRuntimeFile: (relativePath: string, tailLines: number | null) => Promise<string>
    onOpenDirectory?: () => Promise<void>
  }>(),
  {
    mode: 'files',
    title: '',
    allowOpenDirectory: true,
    filesLabels: () => ({}),
    onOpenDirectory: undefined,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const runtimeInfo = ref<UnitRuntimeFilesData | null>(null)
const selectedFile = ref('')
const fileContent = ref('')
const contentError = ref('')
const tailLines = ref<number>(500)
const loadingInfo = ref(false)
const loadingContent = ref(false)
const openingDir = ref(false)

function pickDefaultFile(files: UnitRuntimeFileEntry[]): string {
  const preferred = [
    'logs/error.log',
    'logs/system.log',
    'logs/monitor.log',
    'logs/signal.log',
    'config.yaml',
    'run.py',
  ]
  for (const path of preferred) {
    if (files.some(item => item.relative_path === path)) return path
  }
  return files[0]?.relative_path || ''
}

function formatSize(size: number): string {
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`
  if (size >= 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${size} B`
}

function fileLabel(file: UnitRuntimeFileEntry): string {
  return `${file.relative_path} (${formatSize(file.size)})`
}

async function loadSelectedFile(): Promise<void> {
  if (!props.unitHeader || !selectedFile.value) {
    fileContent.value = ''
    return
  }
  loadingContent.value = true
  contentError.value = ''
  try {
    fileContent.value = await props.loadRuntimeFile(
      selectedFile.value,
      tailLines.value || null,
    )
  } catch (error: unknown) {
    fileContent.value = ''
    contentError.value = error instanceof Error ? error.message : String(error)
  } finally {
    loadingContent.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (!props.unitHeader) return
  loadingInfo.value = true
  contentError.value = ''
  try {
    const info = await props.loadRuntimeInfo()
    runtimeInfo.value = info
    const nextFile = info.files.some(item => item.relative_path === selectedFile.value)
      ? selectedFile.value
      : pickDefaultFile(info.files)
    selectedFile.value = nextFile
    if (nextFile) {
      await loadSelectedFile()
    } else {
      fileContent.value = ''
    }
  } catch (error: unknown) {
    runtimeInfo.value = null
    fileContent.value = ''
    contentError.value = error instanceof Error ? error.message : String(error)
  } finally {
    loadingInfo.value = false
  }
}

function selectFile(relativePath: string): void {
  selectedFile.value = relativePath
  void loadSelectedFile()
}

async function openDirectory(): Promise<void> {
  if (!props.onOpenDirectory) return
  openingDir.value = true
  try {
    await props.onOpenDirectory()
  } finally {
    openingDir.value = false
  }
}

watch(
  () => [props.modelValue, props.unitHeader?.id] as const,
  ([visible, unitId]) => {
    if (!visible || !unitId) {
      if (!visible) {
        runtimeInfo.value = null
        selectedFile.value = ''
        fileContent.value = ''
        contentError.value = ''
        tailLines.value = 500
      }
      return
    }
    void refreshAll()
  },
  { immediate: true },
)
</script>
