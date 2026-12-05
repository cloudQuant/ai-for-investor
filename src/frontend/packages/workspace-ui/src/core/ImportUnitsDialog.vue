<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('tipImportUnits', 'Import Units')"
    width="860px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <el-radio-group v-model="mode">
        <el-radio value="workspace">
          {{ sourceWorkspaceLabel || 'Workspace' }}
        </el-radio>
        <el-radio value="json">
          JSON
        </el-radio>
      </el-radio-group>

      <template v-if="mode === 'workspace'">
        <el-select
          v-model="selectedWorkspaceId"
          filterable
          clearable
          class="w-full"
          @change="handleSourceChange"
        >
          <el-option
            v-for="ws in allWorkspaces"
            :key="ws.id"
            :label="ws.name"
            :value="ws.id"
          />
        </el-select>

        <el-table
          :data="sourceUnits"
          border
          size="small"
          height="320"
          @selection-change="onSelectionChange"
        >
          <el-table-column
            type="selection"
            width="44"
          />
          <el-table-column
            prop="group_name"
            label="Group"
            min-width="120"
          />
          <el-table-column
            prop="display_name"
            label="Name"
            min-width="160"
          />
        </el-table>
      </template>

      <template v-else>
        <div class="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-6 py-8 text-center">
          <el-button
            type="primary"
            plain
            @click="fileInput?.click()"
          >
            JSON
          </el-button>
          <div class="mt-2 text-sm text-slate-600">
            {{ selectedFileName || '-' }}
          </div>
          <input
            ref="fileInput"
            type="file"
            accept=".json"
            class="hidden"
            @change="onFileSelected"
          >
        </div>
      </template>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="submitting"
        @click="handleSubmit"
      >
        {{ ui.t('confirm', 'Import') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type {
  ImportUnitsSubmitPayload,
  WorkspaceSummaryItem,
  WorkspaceUnitRecord,
} from './types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    workspaceId: string
    isCustomWorkspace?: boolean
    rawJsonMode?: boolean
    allWorkspaces: WorkspaceSummaryItem[]
    sourceWorkspaceLabel?: string
    loadSourceUnits: (sourceWorkspaceId: string) => Promise<WorkspaceUnitRecord[]>
    onImport: (payload: ImportUnitsSubmitPayload) => Promise<void>
  }>(),
  {
    isCustomWorkspace: true,
    rawJsonMode: true,
    sourceWorkspaceLabel: '',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const ui = useWorkspaceI18n()
const mode = ref<'workspace' | 'json'>('workspace')
const selectedWorkspaceId = ref('')
const sourceUnits = ref<WorkspaceUnitRecord[]>([])
const selectedUnitIds = ref<string[]>([])
const selectedFile = ref<File | null>(null)
const selectedFileName = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const submitting = ref(false)

async function handleSourceChange(): Promise<void> {
  selectedUnitIds.value = []
  sourceUnits.value = []
  if (!selectedWorkspaceId.value) return
  try {
    sourceUnits.value = await props.loadSourceUnits(selectedWorkspaceId.value)
  } catch {
    sourceUnits.value = []
  }
}

function onSelectionChange(rows: WorkspaceUnitRecord[]): void {
  selectedUnitIds.value = rows.map(r => r.unit)
}

function onFileSelected(event: Event): void {
  const file = (event.target as HTMLInputElement).files?.[0] ?? null
  selectedFile.value = file
  selectedFileName.value = file?.name ?? ''
}

async function handleSubmit(): Promise<void> {
  submitting.value = true
  try {
    if (mode.value === 'workspace') {
      await props.onImport({
        mode: 'workspace',
        source_workspace_id: selectedWorkspaceId.value,
        units: [...selectedUnitIds.value],
      })
    } else {
      const text = selectedFile.value ? await selectedFile.value.text() : '[]'
      const parsed: unknown = JSON.parse(text)
      const items = Array.isArray(parsed)
        ? (parsed as Array<Record<string, unknown>>)
        : (((parsed as { units?: Array<Record<string, unknown>> })?.units) ?? [])
      await props.onImport({
        mode: 'json',
        raw_items: items,
      })
    }
    emit('update:modelValue', false)
  } catch {
    // Error handled by caller
  } finally {
    submitting.value = false
  }
}
</script>
