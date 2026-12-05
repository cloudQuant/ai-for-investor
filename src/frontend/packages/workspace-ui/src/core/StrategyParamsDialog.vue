<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="860px"
    @update:model-value="emit('update:modelValue', $event)"
    @open="initForm"
  >
    <div
      v-if="unit"
      class="space-y-4"
    >
      <el-table
        :data="paramRows"
        border
        size="small"
      >
        <el-table-column
          label="On"
          width="64"
          align="center"
        >
          <template #default="{ row }">
            <el-checkbox
              v-model="row.enabled"
              :disabled="!editableParams"
            />
          </template>
        </el-table-column>
        <el-table-column
          prop="param_name"
          label="Parameter"
          min-width="150"
        >
          <template #default="{ row }">
            <el-input
              v-if="editableParams"
              v-model="row.param_name"
              size="small"
            />
            <span v-else>{{ row.param_name }}</span>
          </template>
        </el-table-column>
        <el-table-column
          prop="param_desc"
          label="Description"
          min-width="160"
        />
        <el-table-column
          prop="param_type"
          label="Type"
          width="100"
          align="center"
        />
        <el-table-column
          label="Value"
          width="180"
        >
          <template #default="{ row }">
            <el-input-number
              v-if="row.param_type === 'numeric'"
              v-model="row.param_value"
              :controls="false"
              :disabled="!editableParams"
              size="small"
              style="width: 100%"
            />
            <el-input
              v-else
              v-model="row.param_value"
              :disabled="!editableParams"
              size="small"
            />
          </template>
        </el-table-column>
      </el-table>

      <div
        v-if="editableParams"
        class="flex gap-2"
      >
        <el-button
          size="small"
          @click="addParam"
        >
          +
        </el-button>
        <el-button
          size="small"
          :disabled="!paramRows.length"
          @click="removeLast"
        >
          -
        </el-button>
      </div>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSave"
      >
        {{ ui.t('confirm', 'Confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type { WorkspaceUnitRecord } from './types'

interface ParamRow {
  param_name: string
  param_desc: string
  param_type: 'numeric' | 'string'
  param_value: number | string
  enabled: boolean
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    unit: WorkspaceUnitRecord | null
    editableParams?: boolean
    title?: string
    onSaveParams: (unitId: string, paramsObj: Record<string, unknown>) => Promise<void>
  }>(),
  {
    editableParams: true,
    title: '',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)
const paramRows = ref<ParamRow[]>([])

function initForm(): void {
  if (!props.unit) return
  const raw = props.unit.strategy_params || {}
  const list = Array.isArray(raw.parameters) ? (raw.parameters as ParamRow[]) : []
  if (list.length > 0) {
    paramRows.value = list.map(item => ({ ...item }))
    return
  }
  paramRows.value = Object.entries(raw)
    .filter(([key]) => key !== 'parameters')
    .map(([key, value]) => ({
      param_name: key,
      param_desc: '',
      param_type: typeof value === 'number' ? 'numeric' : 'string',
      param_value: typeof value === 'number' ? value : String(value ?? ''),
      enabled: true,
    }))
}

watch(
  () => [props.modelValue, props.unit] as const,
  ([open]) => {
    if (open) initForm()
  },
  { immediate: true },
)

function addParam(): void {
  paramRows.value.push({
    param_name: '',
    param_desc: '',
    param_type: 'numeric',
    param_value: 0,
    enabled: true,
  })
}

function removeLast(): void {
  paramRows.value.pop()
}

async function handleSave(): Promise<void> {
  if (!props.unit) return
  saving.value = true
  try {
    const paramsObj: Record<string, unknown> = {
      parameters: paramRows.value.map(row => ({ ...row })),
    }
    for (const row of paramRows.value) {
      if (row.enabled && row.param_name) {
        paramsObj[row.param_name] = row.param_value
      }
    }
    await props.onSaveParams(props.unit.unit, paramsObj)
    emit('update:modelValue', false)
    emit('saved')
  } catch {
    // Handled by caller
  } finally {
    saving.value = false
  }
}
</script>
