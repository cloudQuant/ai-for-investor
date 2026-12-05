<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('tipDataSource', 'Workspace Data Source')"
    width="720px"
    @update:model-value="emit('update:modelValue', $event)"
    @open="initForm"
  >
    <el-form
      :model="form"
      label-width="110px"
    >
      <el-form-item label="Type">
        <el-radio-group v-model="form.type">
          <el-radio value="csv">
            CSV
          </el-radio>
          <el-radio value="mysql">
            MySQL
          </el-radio>
          <el-radio value="postgresql">
            PostgreSQL
          </el-radio>
          <el-radio value="mongodb">
            MongoDB
          </el-radio>
        </el-radio-group>
      </el-form-item>

      <template v-if="form.type === 'csv'">
        <el-form-item label="Directory">
          <el-input v-model="form.csv.directory_path" />
        </el-form-item>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="Delimiter">
              <el-input
                v-model="form.csv.delimiter"
                maxlength="3"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Encoding">
              <el-input v-model="form.csv.encoding" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Header">
              <el-switch v-model="form.csv.has_header" />
            </el-form-item>
          </el-col>
        </el-row>
      </template>

      <template v-else-if="form.type === 'mysql'">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Host">
              <el-input v-model="form.mysql.host" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Port">
              <el-input-number
                v-model="form.mysql.port"
                :min="1"
                :max="65535"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Database">
              <el-input v-model="form.mysql.database" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Table">
              <el-input v-model="form.mysql.table" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Username">
              <el-input v-model="form.mysql.username" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Password">
              <el-input
                v-model="form.mysql.password"
                type="password"
                show-password
              />
            </el-form-item>
          </el-col>
        </el-row>
      </template>

      <template v-else-if="form.type === 'postgresql'">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Host">
              <el-input v-model="form.postgresql.host" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Port">
              <el-input-number
                v-model="form.postgresql.port"
                :min="1"
                :max="65535"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="Database">
              <el-input v-model="form.postgresql.database" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Schema">
              <el-input v-model="form.postgresql.schema" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Table">
              <el-input v-model="form.postgresql.table" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Username">
              <el-input v-model="form.postgresql.username" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Password">
              <el-input
                v-model="form.postgresql.password"
                type="password"
                show-password
              />
            </el-form-item>
          </el-col>
        </el-row>
      </template>

      <template v-else-if="form.type === 'mongodb'">
        <el-form-item label="URI">
          <el-input v-model="form.mongodb.uri" />
        </el-form-item>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Database">
              <el-input v-model="form.mongodb.database" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Collection">
              <el-input v-model="form.mongodb.collection" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="Username">
              <el-input v-model="form.mongodb.username" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Password">
              <el-input
                v-model="form.mongodb.password"
                type="password"
                show-password
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Auth DB">
              <el-input v-model="form.mongodb.auth_source" />
            </el-form-item>
          </el-col>
        </el-row>
      </template>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSave"
      >
        {{ ui.t('save', 'Save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useWorkspaceI18n } from '../core/i18n'
import type { WorkspaceDataSourceConfig } from '../core/types'

const props = defineProps<{
  modelValue: boolean
  config: Partial<WorkspaceDataSourceConfig> | null
  onSave: (payload: WorkspaceDataSourceConfig) => Promise<void>
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)

function createDefaultConfig(): WorkspaceDataSourceConfig {
  return {
    type: 'csv',
    csv: {
      directory_path: '',
      delimiter: ',',
      encoding: 'utf-8',
      has_header: true,
    },
    mysql: {
      host: '127.0.0.1',
      port: 3306,
      database: '',
      username: '',
      password: '',
      table: '',
    },
    postgresql: {
      host: '127.0.0.1',
      port: 5432,
      database: '',
      schema: 'public',
      username: '',
      password: '',
      table: '',
    },
    mongodb: {
      uri: 'mongodb://127.0.0.1:27017',
      database: '',
      collection: '',
      username: '',
      password: '',
      auth_source: 'admin',
    },
  }
}

const form = ref<WorkspaceDataSourceConfig>(createDefaultConfig())

function initForm(): void {
  const defaults = createDefaultConfig()
  const source = props.config
  if (!source) {
    form.value = defaults
    return
  }
  const legacyCsv = source.csv as Record<string, unknown> | undefined
  form.value = {
    ...defaults,
    ...source,
    type: source.type || 'csv',
    csv: {
      ...defaults.csv,
      ...(source.csv || {}),
      directory_path:
        source.csv?.directory_path
        || (typeof legacyCsv?.file_path === 'string' ? legacyCsv.file_path : '')
        || defaults.csv.directory_path,
    },
    mysql: { ...defaults.mysql, ...(source.mysql || {}) },
    postgresql: { ...defaults.postgresql, ...(source.postgresql || {}) },
    mongodb: { ...defaults.mongodb, ...(source.mongodb || {}) },
  }
}

watch(
  () => [props.modelValue, props.config] as const,
  ([open]) => {
    if (open) initForm()
  },
  { immediate: true },
)

async function handleSave(): Promise<void> {
  saving.value = true
  try {
    await props.onSave(JSON.parse(JSON.stringify(form.value)) as WorkspaceDataSourceConfig)
    emit('update:modelValue', false)
    emit('saved')
  } catch {
    // Error handled by caller; keep dialog open
  } finally {
    saving.value = false
  }
}

defineExpose({ form, saving, initForm, handleSave })
</script>
