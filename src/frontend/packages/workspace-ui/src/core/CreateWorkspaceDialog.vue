<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="480px"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="resetForm"
  >
    <el-form
      label-width="90px"
      @submit.prevent
    >
      <el-form-item :label="ui.t('wsNameLabel', 'Name')">
        <el-input
          v-model="form.name"
          :maxlength="maxNameLength"
          show-word-limit
          :placeholder="ui.t('wsNamePlaceholder', 'Enter workspace name')"
        />
      </el-form-item>
      <el-form-item :label="ui.t('wsDescLabel', 'Description')">
        <el-input
          v-model="form.description"
          type="textarea"
          :rows="3"
          :maxlength="maxDescLength"
          show-word-limit
          :placeholder="ui.t('wsDescPlaceholder', 'Optional description')"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="submitting"
        @click="handleSubmit"
      >
        {{ workspace ? ui.t('save', 'Save') : ui.t('confirm', 'Confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type { CreateWorkspacePayload, WorkspaceSummaryItem } from './types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    workspace?: WorkspaceSummaryItem | null
    workspaceType?: string
    title?: string
    maxNameLength?: number
    maxDescLength?: number
    onSave: (payload: CreateWorkspacePayload) => Promise<void>
  }>(),
  {
    workspace: null,
    workspaceType: 'research',
    title: '',
    maxNameLength: 200,
    maxDescLength: 500,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const submitting = ref(false)
const form = ref<CreateWorkspacePayload>({
  name: '',
  description: '',
})

function syncFromWorkspace(): void {
  form.value = {
    name: props.workspace?.name || '',
    description: props.workspace?.description || '',
  }
}

watch(
  () => [props.modelValue, props.workspace] as const,
  ([open]) => {
    if (open) syncFromWorkspace()
  },
  { immediate: true },
)

function resetForm(): void {
  if (!props.workspace) {
    form.value = { name: '', description: '' }
  }
}

async function handleSubmit(): Promise<void> {
  const trimmed = form.value.name.trim()
  if (!trimmed || trimmed.length > props.maxNameLength) return
  submitting.value = true
  try {
    await props.onSave({
      name: trimmed,
      description: form.value.description.trim(),
    })
    emit('saved')
    emit('update:modelValue', false)
  } catch {
    // Error feedback handled by caller callback
  } finally {
    submitting.value = false
  }
}
</script>
