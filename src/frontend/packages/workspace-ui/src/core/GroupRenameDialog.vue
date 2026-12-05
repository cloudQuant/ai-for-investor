<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="480px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div
      v-if="showChips && unitNames.length"
      class="mb-3 flex flex-wrap gap-1"
    >
      <el-tag
        v-for="name in unitNames"
        :key="name"
        size="small"
      >
        {{ name }}
      </el-tag>
    </div>

    <el-form
      :model="form"
      label-width="110px"
    >
      <el-form-item label="Mode">
        <el-radio-group
          v-model="form.mode"
          class="flex flex-col gap-2"
        >
          <el-radio
            v-for="mode in modes"
            :key="mode"
            :value="mode"
          >
            {{ mode }}
            <el-input
              v-if="mode === 'custom'"
              v-model="form.value"
              :disabled="form.mode !== 'custom'"
              style="width: 200px; margin-left: 8px"
            />
            <span
              v-if="mode === 'replace' && form.mode === 'replace'"
              class="ml-2 inline-flex items-center gap-1"
            >
              <el-input
                v-model="form.search"
                size="small"
                style="width: 96px"
              />
              <span>-&gt;</span>
              <el-input
                v-model="form.replace"
                size="small"
                style="width: 96px"
              />
            </span>
          </el-radio>
        </el-radio-group>
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSubmit"
      >
        {{ ui.t('confirm', 'Confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type { RenamePayload } from './types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    unitNames: string[]
    modes?: string[]
    title?: string
    showChips?: boolean
    onSave: (payload: RenamePayload) => Promise<void>
  }>(),
  {
    modes: () => ['custom', 'strategy', 'symbol', 'symbol_name', 'category', 'replace'],
    title: '',
    showChips: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)
const form = ref<RenamePayload>({
  mode: 'custom',
  value: '',
  search: '',
  replace: '',
})

async function handleSubmit(): Promise<void> {
  saving.value = true
  try {
    await props.onSave({ ...form.value })
    emit('update:modelValue', false)
    emit('saved')
  } catch {
    // Handled by caller
  } finally {
    saving.value = false
  }
}
</script>
