<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="720px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ ui.t('metaSelected', 'Selected') }}
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ units.length }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ ui.t('tipGroupLink', 'Linked Group') }}
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ groupName.trim() || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Groups
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ existingGroupCount }}
          </div>
        </div>
      </div>

      <el-form label-width="100px">
        <el-form-item :label="ui.t('tipGroupLink', 'Group')">
          <el-input v-model="groupName" />
        </el-form-item>
      </el-form>

      <div class="flex flex-wrap gap-2">
        <el-tag
          v-for="u in units"
          :key="u.unit"
          size="small"
          effect="plain"
        >
          {{ u.display_name }}
        </el-tag>
      </div>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        :loading="loading"
        @click="submitGroup('')"
      >
        Clear
      </el-button>
      <el-button
        type="primary"
        :loading="loading"
        @click="submitGroup(groupName)"
      >
        {{ ui.t('save', 'Save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type { WorkspaceUnitRecord } from './types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    units: WorkspaceUnitRecord[]
    existingGroupCount?: number
    initialGroupName?: string
    title?: string
    loading?: boolean
    onSave: (unitIds: string[], linkedGroup: string) => Promise<void>
  }>(),
  {
    existingGroupCount: 0,
    initialGroupName: '',
    title: '',
    loading: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const ui = useWorkspaceI18n()
const groupName = ref('')

watch(
  () => [props.modelValue, props.initialGroupName] as const,
  ([open, initial]) => {
    if (open) groupName.value = initial || ''
  },
  { immediate: true },
)

async function submitGroup(target: string): Promise<void> {
  try {
    await props.onSave(
      props.units.map(item => item.unit),
      target,
    )
    emit('update:modelValue', false)
  } catch {
    // Handled by caller
  }
}
</script>
