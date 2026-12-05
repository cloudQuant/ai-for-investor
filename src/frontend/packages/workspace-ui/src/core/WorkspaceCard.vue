<template>
  <el-card
    class="workspace-card"
    :class="{ 'workspace-card--selected': selected }"
    shadow="hover"
  >
    <template #header>
      <div class="workspace-card-head">
        <div
          class="workspace-card-title"
          @click.stop="emit('click')"
        >
          <el-checkbox
            class="workspace-card-select"
            :model-value="selected"
            @change="emit('toggle-select')"
            @click.stop
          />
          <el-icon
            class="workspace-card-icon"
            aria-hidden="true"
          >
            <FolderOpened />
          </el-icon>
          <span class="workspace-card-name">{{ workspace.name }}</span>
        </div>
        <el-tag
          :type="statusTagType"
          size="small"
        >
          {{ statusLabel }}
        </el-tag>
      </div>
    </template>

    <div
      class="workspace-card-body"
      @click.stop="emit('click')"
    >
      <p class="workspace-card-description">
        {{ workspace.description || '-' }}
      </p>
      <div class="workspace-card-counts">
        <span>{{ unitCountText }}</span>
        <span>{{ completedCountText }}</span>
      </div>
      <div class="workspace-card-times">
        <div>{{ createdText }}</div>
        <div>{{ updatedText }}</div>
      </div>
    </div>

    <div class="workspace-card-actions">
      <el-button
        v-if="canEdit"
        size="small"
        @click.stop="emit('edit')"
      >
        {{ ui.t('wsEdit', 'Edit') }}
      </el-button>
      <el-button
        v-if="canDelete"
        size="small"
        type="danger"
        plain
        @click.stop="emit('delete')"
      >
        {{ ui.t('wsDelete', 'Delete') }}
      </el-button>
    </div>
  </el-card>
</template>

<script setup lang="ts">
import { FolderOpened } from '@element-plus/icons-vue'
import { useWorkspaceI18n } from './i18n'
import type { WorkspaceSummaryItem } from './types'

withDefaults(
  defineProps<{
    workspace: WorkspaceSummaryItem
    variant?: string
    selected?: boolean
    canEdit?: boolean
    canDelete?: boolean
    statusLabel?: string
    statusTagType?: 'primary' | 'success' | 'warning' | 'info' | 'danger'
    unitCountText?: string
    completedCountText?: string
    createdText?: string
    updatedText?: string
  }>(),
  {
    variant: 'catalog',
    selected: false,
    canEdit: true,
    canDelete: true,
    statusLabel: '',
    statusTagType: 'info',
    unitCountText: '',
    completedCountText: '',
    createdText: '',
    updatedText: '',
  },
)

const emit = defineEmits<{
  click: []
  edit: []
  delete: []
  'toggle-select': []
}>()

const ui = useWorkspaceI18n()
</script>

<style scoped>
.workspace-card {
  height: 100%;
  margin-bottom: 0;
  border-color: var(--border-color);
  background: var(--bg-color);
  color: var(--text-color-primary);
  cursor: pointer;
}

.workspace-card--selected {
  box-shadow: 0 0 0 2px var(--primary-color);
}

.workspace-card-head,
.workspace-card-title,
.workspace-card-counts,
.workspace-card-actions {
  display: flex;
  align-items: center;
}

.workspace-card-head {
  justify-content: space-between;
  gap: 10px;
}

.workspace-card-title {
  min-width: 0;
  gap: 8px;
}

.workspace-card-name {
  overflow: hidden;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workspace-card-body {
  display: grid;
  gap: 10px;
  font-size: 14px;
}

.workspace-card-counts {
  justify-content: space-between;
  gap: 12px;
}

.workspace-card-times {
  display: grid;
  gap: 3px;
  font-size: 12px;
  color: var(--text-color-secondary);
}

.workspace-card-actions {
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color-light);
}
</style>
