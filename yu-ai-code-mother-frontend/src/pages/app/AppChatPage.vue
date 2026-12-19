<template>
  <div id="appChatPage">
    <!-- 顶部栏 -->
    <div class="header-bar">
      <div class="header-left">
        <h1 class="app-name">{{ appInfo?.appName || '网站生成器' }}</h1>
        <a-tag v-if="appInfo?.codeGenType" color="blue" class="code-gen-type-tag">
          {{ formatCodeGenType(appInfo.codeGenType) }}
        </a-tag>
      </div>
      <div class="header-right">
        <a-button type="default" @click="showAppDetail">
          <template #icon>
            <InfoCircleOutlined />
          </template>
          应用详情
        </a-button>
        <a-button
          type="primary"
          ghost
          @click="downloadCode"
          :loading="downloading"
          :disabled="!isOwner"
        >
          <template #icon>
            <DownloadOutlined />
          </template>
          下载代码
        </a-button>
        <a-button type="primary" @click="deployApp" :loading="deploying">
          <template #icon>
            <CloudUploadOutlined />
          </template>
          部署应用
        </a-button>
      </div>
    </div>

    <!-- 主要内容区域 -->
    <div class="main-content">
      <!-- 左侧对话区域 -->
      <div class="chat-section">
        <!-- 消息区域 -->
        <div class="messages-container" ref="messagesContainer">
          <!-- 加载更多按钮 -->
          <div v-if="hasMoreHistory" class="load-more-container">
            <a-button type="link" @click="loadMoreHistory" :loading="loadingHistory" size="small">
              加载更多历史消息
            </a-button>
          </div>
          <div v-for="(message, index) in messages" :key="index" class="message-item">
            <div v-if="message.type === 'user'" class="user-message">
              <div class="message-content">{{ message.content }}</div>
              <div class="message-avatar">
                <a-avatar :src="loginUserStore.loginUser.userAvatar" />
              </div>
            </div>
            <div v-else class="ai-message">
              <div class="message-avatar">
                <a-avatar :src="aiAvatar" />
              </div>
              <div class="message-content">
                <MarkdownRenderer v-if="message.content" :content="message.content" />
                <div v-if="message.loading" class="loading-indicator">
                  <a-spin size="small" />
                  <span>AI 正在思考...</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 选中元素信息展示 -->
        <a-alert
          v-if="selectedElementInfo"
          class="selected-element-alert"
          type="info"
          closable
          @close="clearSelectedElement"
        >
          <template #message>
            <div class="selected-element-info">
              <div class="element-header">
                <span class="element-tag">
                  选中元素：{{ selectedElementInfo.tagName.toLowerCase() }}
                </span>
                <span v-if="selectedElementInfo.id" class="element-id">
                  #{{ selectedElementInfo.id }}
                </span>
                <span v-if="selectedElementInfo.className" class="element-class">
                  .{{ selectedElementInfo.className.split(' ').join('.') }}
                </span>
              </div>
              <div class="element-details">
                <div v-if="selectedElementInfo.textContent" class="element-item">
                  内容: {{ selectedElementInfo.textContent.substring(0, 50) }}
                  {{ selectedElementInfo.textContent.length > 50 ? '...' : '' }}
                </div>
                <div v-if="selectedElementInfo.pagePath" class="element-item">
                  页面路径: {{ selectedElementInfo.pagePath }}
                </div>
                <div class="element-item">
                  选择器:
                  <code class="element-selector-code">{{ selectedElementInfo.selector }}</code>
                </div>
              </div>
            </div>
          </template>
        </a-alert>

        <!-- 用户消息输入框 -->
        <div class="input-container">
          <div v-if="isOwner && quota" class="quota-bar" :class="{ unavailable: !quota.serviceAvailable }">
            <span v-if="quota.serviceAvailable">
              今日剩余：首次 {{ quota.admin ? '不限' : quota.initialRemaining }} 次 · 修改
              {{ quota.admin ? '不限' : quota.editRemaining }} 次 · Token
              {{ quota.admin ? '个人不限额' : formatToken(quota.tokenRemaining) }}
            </span>
            <span v-else>AI 额度服务暂不可用，当前不能启动新任务</span>
          </div>
          <div v-if="isGenerating" class="quota-bar" role="status">
            <span>{{ phaseText }}。离开页面后任务仍会运行并消耗额度。</span>
            <a-button v-if="taskId" danger size="small" :loading="stopping" @click="stopTask">
              停止生成
            </a-button>
          </div>
          <div v-else-if="taskNotice" class="quota-bar unavailable" role="status">{{ taskNotice }}</div>
          <div class="input-wrapper">
            <a-tooltip v-if="!isOwner" title="无法在别人的作品下对话哦~" placement="top">
              <a-textarea
                v-model:value="userInput"
                :placeholder="getInputPlaceholder()"
                :rows="4"
                :maxlength="1000"
                @keydown.enter.prevent="sendMessage"
                :disabled="isGenerating || !isOwner"
              />
            </a-tooltip>
            <a-textarea
              v-else
              v-model:value="userInput"
              :placeholder="getInputPlaceholder()"
              :rows="4"
              :maxlength="1000"
              @keydown.enter.prevent="sendMessage"
              :disabled="isGenerating"
            />
            <div class="input-actions">
              <a-button
                type="primary"
                @click="sendMessage"
                :loading="isGenerating"
                :disabled="!isOwner"
              >
                <template #icon>
                  <SendOutlined />
                </template>
              </a-button>
            </div>
          </div>
        </div>
      </div>
      <!-- 右侧网页展示区域 -->
      <div class="preview-section">
        <div class="preview-header">
          <h3>生成后的网页展示</h3>
          <div class="preview-actions">
            <a-button
              v-if="isOwner && previewUrl"
              type="link"
              :danger="isEditMode"
              @click="toggleEditMode"
              :class="{ 'edit-mode-active': isEditMode }"
              style="padding: 0; height: auto; margin-right: 12px"
            >
              <template #icon>
                <EditOutlined />
              </template>
              {{ isEditMode ? '退出编辑' : '编辑模式' }}
            </a-button>
            <a-button v-if="previewUrl" type="link" @click="openInNewTab">
              <template #icon>
                <ExportOutlined />
              </template>
              新窗口打开
            </a-button>
          </div>
        </div>
        <div class="preview-content">
          <div v-if="!previewUrl && !isGenerating" class="preview-placeholder">
            <div class="placeholder-icon">🌐</div>
            <p>网站文件生成完成后将在这里展示</p>
          </div>
          <div v-else-if="isGenerating" class="preview-loading">
            <a-spin size="large" />
            <p>{{ phaseText }}</p>
          </div>
          <iframe
            v-else
            :src="previewUrl"
            class="preview-iframe"
            frameborder="0"
            @load="onIframeLoad"
          ></iframe>
        </div>
      </div>
    </div>

    <!-- 应用详情弹窗 -->
    <AppDetailModal
      v-model:open="appDetailVisible"
      :app="appInfo"
      :show-actions="isOwner || isAdmin"
      @edit="editApp"
      @delete="deleteApp"
    />

    <!-- 部署成功弹窗 -->
    <DeploySuccessModal
      v-model:open="deployModalVisible"
      :deploy-url="deployUrl"
      @open-site="openDeployedSite"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, nextTick, onUnmounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { useLoginUserStore } from '@/stores/loginUser'
import {
  getAppVoById,
  deployApp as deployAppApi,
  deleteApp as deleteAppApi,
} from '@/api/appController'
import { listAppChatHistory } from '@/api/chatHistoryController'
import { CodeGenTypeEnum, formatCodeGenType } from '@/utils/codeGenTypes'
import request from '@/request'
import { createWriteFileTypewriter, type TypewriterController } from '@/utils/typewriterQueue'
import { getAiQuota, type AiQuota } from '@/api/aiCostController'

import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
import AppDetailModal from '@/components/AppDetailModal.vue'
import DeploySuccessModal from '@/components/DeploySuccessModal.vue'
import aiAvatar from '@/assets/aiAvatar.png'
import { API_BASE_URL, getStaticPreviewUrl } from '@/config/env'
import { VisualEditor, type ElementInfo } from '@/utils/visualEditor'

import {
  CloudUploadOutlined,
  SendOutlined,
  ExportOutlined,
  InfoCircleOutlined,
  DownloadOutlined,
  EditOutlined,
} from '@ant-design/icons-vue'

const route = useRoute()
const router = useRouter()
const loginUserStore = useLoginUserStore()

// 应用信息
const appInfo = ref<API.AppVO>()
const appId = ref<any>()

// 对话相关
interface Message {
  type: 'user' | 'ai'
  content: string
  loading?: boolean
  createTime?: string
}

const messages = ref<Message[]>([])
const userInput = ref('')
const isGenerating = ref(false)
const quota = ref<AiQuota>()
const messagesContainer = ref<HTMLElement>()

const formatToken = (value: number) => new Intl.NumberFormat('zh-CN').format(value)
const fetchQuota = async () => {
  if (!loginUserStore.loginUser.id) return
  try {
    const res = await getAiQuota()
    if (res.data.code === 0) quota.value = res.data.data
  } catch {
    quota.value = quota.value ? { ...quota.value, serviceAvailable: false } : undefined
  }
}

// 对话历史相关
const loadingHistory = ref(false)
const hasMoreHistory = ref(false)
const lastCreateTime = ref<string>()
const historyLoaded = ref(false)

// 预览相关
const previewUrl = ref('')
const previewReady = ref(false)

// 部署相关
const deploying = ref(false)
const deployModalVisible = ref(false)
const deployUrl = ref('')

// 下载相关
const downloading = ref(false)

// 可视化编辑相关
const isEditMode = ref(false)
const selectedElementInfo = ref<ElementInfo | null>(null)
const visualEditor = new VisualEditor({
  onElementSelected: (elementInfo: ElementInfo) => {
    selectedElementInfo.value = elementInfo
  },
})

// 权限相关
const isOwner = computed(() => {
  return appInfo.value?.userId === loginUserStore.loginUser.id
})

const isAdmin = computed(() => {
  return loginUserStore.loginUser.userRole === 'admin'
})

// 应用详情相关
const appDetailVisible = ref(false)

// 显示应用详情
const showAppDetail = () => {
  appDetailVisible.value = true
}

// 加载对话历史
const loadChatHistory = async (isLoadMore = false) => {
  if (!appId.value || loadingHistory.value) return
  loadingHistory.value = true
  try {
    const params: API.listAppChatHistoryParams = {
      appId: appId.value,
      pageSize: 10,
    }
    // 如果是加载更多，传递最后一条消息的创建时间作为游标
    if (isLoadMore && lastCreateTime.value) {
      params.lastCreateTime = lastCreateTime.value
    }
    const res = await listAppChatHistory(params)
    if (res.data.code === 0 && res.data.data) {
      const chatHistories = res.data.data.records || []
      if (chatHistories.length > 0) {
        // 将对话历史转换为消息格式，并按时间正序排列（老消息在前）
        const historyMessages: Message[] = chatHistories
          .map((chat) => ({
            type: (chat.messageType === 'user' ? 'user' : 'ai') as 'user' | 'ai',
            content: chat.message || '',
            createTime: chat.createTime,
          }))
          .reverse() // 反转数组，让老消息在前
        if (isLoadMore) {
          // 加载更多时，将历史消息添加到开头
          messages.value.unshift(...historyMessages)
        } else {
          // 初始加载，直接设置消息列表
          messages.value = historyMessages
        }
        // 更新游标
        lastCreateTime.value = chatHistories[chatHistories.length - 1]?.createTime
        // 检查是否还有更多历史
        hasMoreHistory.value = chatHistories.length === 10
      } else {
        hasMoreHistory.value = false
      }
      historyLoaded.value = true
    }
  } catch (error) {
    console.error('加载对话历史失败：', error)
    message.error('加载对话历史失败')
  } finally {
    loadingHistory.value = false
  }
}

// 加载更多历史消息
const loadMoreHistory = async () => {
  await loadChatHistory(true)
}

// 获取应用信息
const fetchAppInfo = async () => {
  const id = route.params.id as string
  if (!id) {
    message.error('应用ID不存在')
    router.push('/')
    return
  }

  appId.value = id

  try {
    const res = await getAppVoById({ id: id as unknown as number })
    if (res.data.code === 0 && res.data.data) {
      appInfo.value = res.data.data

      // 先加载对话历史
      await loadChatHistory()
      if ((isOwner.value || isAdmin.value) && await recoverTask()) return
      // 如果有至少2条对话记录，展示对应的网站
      if (messages.value.length >= 2) {
        updatePreview()
      }
      // 检查是否需要自动发送初始提示词
      // 只有在是自己的应用且没有对话历史时才自动发送
      if (
        appInfo.value.initPrompt &&
        isOwner.value &&
        messages.value.length === 0 &&
        historyLoaded.value
      ) {
        await sendInitialMessage(appInfo.value.initPrompt)
      }
    } else {
      message.error('获取应用信息失败')
      router.push('/')
    }
  } catch (error) {
    console.error('获取应用信息失败：', error)
    message.error('获取应用信息失败')
    router.push('/')
  }
}

// 发送初始消息
const sendInitialMessage = async (prompt: string) => {
  // 添加用户消息
  messages.value.push({
    type: 'user',
    content: prompt,
  })

  // 添加AI消息占位符
  const aiMessageIndex = messages.value.length
  messages.value.push({
    type: 'ai',
    content: '',
    loading: true,
  })

  await nextTick()
  scrollToBottom()

  // 开始生成
  isGenerating.value = true
  await generateCode(prompt, aiMessageIndex, true)
}

// 发送消息
const sendMessage = async () => {
  if (!userInput.value.trim() || isGenerating.value) {
    return
  }

  let message = userInput.value.trim()
  // 如果有选中的元素，将元素信息添加到提示词中
  if (selectedElementInfo.value) {
    let elementContext = `\n\n选中元素信息：`
    if (selectedElementInfo.value.pagePath) {
      elementContext += `\n- 页面路径: ${selectedElementInfo.value.pagePath}`
    }
    elementContext += `\n- 标签: ${selectedElementInfo.value.tagName.toLowerCase()}\n- 选择器: ${selectedElementInfo.value.selector}`
    if (selectedElementInfo.value.textContent) {
      elementContext += `\n- 当前内容: ${selectedElementInfo.value.textContent.substring(0, 100)}`
    }
    message += elementContext
  }
  userInput.value = ''
  // 添加用户消息（包含元素信息）
  messages.value.push({
    type: 'user',
    content: message,
  })

  // 发送消息后，清除选中元素并退出编辑模式
  if (selectedElementInfo.value) {
    clearSelectedElement()
    if (isEditMode.value) {
      toggleEditMode()
    }
  }

  // 添加AI消息占位符
  const aiMessageIndex = messages.value.length
  messages.value.push({
    type: 'ai',
    content: '',
    loading: true,
  })

  await nextTick()
  scrollToBottom()

  // 开始生成
  isGenerating.value = true
  await generateCode(message, aiMessageIndex)
}

type Task = {
  taskId: string
  seq: number | string
  phase: string
  content: string
  reason?: string
  terminal: boolean
}

const tasksPath = () => `/app/${appId.value}/tasks`
const taskId = ref('')
const taskPhase = ref('')
const taskNotice = ref('')
const stopping = ref(false)
const phaseText = computed(() => {
  if (stopping.value) return '正在停止任务'
  if (taskPhase.value === 'BUILDING') return '正在构建 Vue 工程'
  if (taskPhase.value === 'RECONNECTING') return '连接中断，正在恢复进度'
  if (taskPhase.value === 'GENERATING') return '正在生成网站'
  return '正在准备生成'
})
let disposed = false
let source: EventSource | undefined
let writer: TypewriterController | undefined
let retryTimer: ReturnType<typeof setTimeout> | undefined

const closeSubscription = () => {
  source?.close()
  source = undefined
  clearTimeout(retryTimer)
}

const showTask = (task: Task, target: Message) => {
  if (disposed) return
  closeSubscription()
  writer?.cancel()
  const makeWriter = () => createWriteFileTypewriter({
    append: (content) => {
      target.content += content
      target.loading = false
      void nextTick(scrollToBottom)
    },
  })
  writer = makeWriter()
  taskId.value = task.taskId
  taskPhase.value = task.phase
  taskNotice.value = ''
  isGenerating.value = !task.terminal
  let cursor = Number(task.seq)
  target.content = task.content
  target.loading = !task.content && !task.terminal

  const finish = async (value: Task) => {
    closeSubscription()
    stopping.value = false
    target.loading = false
    writer?.cancel()
    target.content = value.content || value.reason || '任务已结束'
    taskNotice.value = value.reason || ''
    isGenerating.value = false
    void fetchQuota()
    if (value.phase === 'COMPLETED') {
      const result = await getAppVoById({ id: appId.value })
      if (disposed || taskId.value !== value.taskId || isGenerating.value) return
      if (result.data.data) appInfo.value = result.data.data
      updatePreview()
    }
  }
  if (task.terminal) {
    void finish(task)
    return
  }
  const connect = () => {
    if (disposed || !isGenerating.value) return
    const base = request.defaults.baseURL || API_BASE_URL
    const stream = new EventSource(
      `${base}${tasksPath()}/${task.taskId}/events?after=${cursor}`,
      { withCredentials: true },
    )
    source = stream
    const retry = () => {
      if (stream !== source) return
      closeSubscription()
      taskPhase.value = 'RECONNECTING'
      retryTimer = setTimeout(connect, 2000)
    }
    stream.onerror = retry
    stream.onopen = () => { taskPhase.value = task.phase }
    stream.addEventListener('business-error', () => {
      closeSubscription()
      writer?.cancel()
      taskNotice.value = '无法读取任务，请检查登录状态和访问权限。'
      isGenerating.value = false
      target.loading = false
    })
    for (const name of ['snapshot', 'delta', 'terminal']) {
      stream.addEventListener(name, (event) => {
        if (stream !== source) return
        const value: Task = JSON.parse((event as MessageEvent).data)
        if (value.taskId !== task.taskId) return
        const seq = Number(value.seq)
        if (name === 'terminal') {
          void finish(value)
          return
        }
        if (name === 'delta' && seq <= cursor) return
        if (name === 'delta' && seq !== cursor + 1) return retry()
        cursor = seq
        task.phase = taskPhase.value = value.phase
        if (name === 'snapshot') {
          writer?.cancel()
          target.content = value.content
          target.loading = !target.content
          writer = makeWriter()
          void nextTick(scrollToBottom)
        } else if (value.content) {
          writer?.enqueue(value.content)
        }
      })
    }
  }
  connect()
}

const recoverTask = async () => {
  const { data } = await request.get(`${tasksPath()}/latest`)
  if (disposed) return true
  if (data.code !== 0) {
    taskNotice.value = '无法查询生成进度，请刷新重试。'
    return true
  }
  const latest: Task | null = data.data
  if (!latest) return false
  if (latest.terminal) {
    taskNotice.value = latest.reason || ''
    if (latest.phase === 'COMPLETED') updatePreview()
    if (latest.content && messages.value[messages.value.length - 1]?.type !== 'ai') {
      messages.value.push({ type: 'ai', content: latest.content })
    }
  } else {
    messages.value.push({ type: 'ai', content: '', loading: true })
    showTask(latest, messages.value[messages.value.length - 1])
  }
  return true
}

const stopTask = async () => {
  if (!taskId.value || stopping.value) return
  stopping.value = true
  try {
    const { data } = await request.post(`${tasksPath()}/${taskId.value}/stop`)
    if (data.code !== 0) throw new Error()
  } catch {
    stopping.value = false
    message.error('停止请求失败，请重试')
  }
}

const generateCode = async (userMessage: string, aiMessageIndex: number, initial = false) => {
  const target = messages.value[aiMessageIndex]
  taskId.value = ''
  taskNotice.value = ''
  taskPhase.value = 'STARTING'
  const requestKey = initial ? `initial-${appId.value}` :
    Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, '0')).join('')
  const create = () => request.post(tasksPath(), { requestKey, message: userMessage })
  try {
    // A lost POST response may already have started the worker. Reuse its key.
    const { data } = await create().catch(() => {
      if (disposed) throw new Error('Page closed')
      return create()
    })
    if (data.code === 0) return showTask(data.data, target)
    if (data.code === 42903) {
      const latest = await request.get(`${tasksPath()}/latest`)
      if (latest.data.data && !latest.data.data.terminal) return showTask(latest.data.data, target)
    }
    target.content = data.message || '任务创建失败'
  } catch {
    target.content = '未能确认任务状态，请刷新页面恢复进度。'
  }
  target.loading = false
  isGenerating.value = false
  void fetchQuota()
}

// 更新预览
const updatePreview = () => {
  if (appId.value) {
    const codeGenType = appInfo.value?.codeGenType || CodeGenTypeEnum.HTML
    const newPreviewUrl = getStaticPreviewUrl(codeGenType, appId.value)
    previewUrl.value = newPreviewUrl
    previewReady.value = true
  }
}

// 滚动到底部
const scrollToBottom = () => {
  if (messagesContainer.value) {
    messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight
  }
}

// 下载代码
const downloadCode = async () => {
  if (!appId.value) {
    message.error('应用ID不存在')
    return
  }
  downloading.value = true
  try {
    const API_BASE_URL = request.defaults.baseURL || ''
    const url = `${API_BASE_URL}/app/download/${appId.value}`
    const response = await fetch(url, {
      method: 'GET',
      credentials: 'include',
    })
    if (!response.ok) {
      throw new Error(`下载失败: ${response.status}`)
    }
    // 获取文件名
    const contentDisposition = response.headers.get('Content-Disposition')
    const fileName = contentDisposition?.match(/filename="(.+)"/)?.[1] || `app-${appId.value}.zip`
    // 下载文件
    const blob = await response.blob()
    const downloadUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = downloadUrl
    link.download = fileName
    link.click()
    // 清理
    URL.revokeObjectURL(downloadUrl)
    message.success('代码下载成功')
  } catch (error) {
    console.error('下载失败：', error)
    message.error('下载失败，请重试')
  } finally {
    downloading.value = false
  }
}

// 部署应用
const deployApp = async () => {
  if (!appId.value) {
    message.error('应用ID不存在')
    return
  }

  deploying.value = true
  try {
    const res = await deployAppApi({
      appId: appId.value as unknown as number,
    })

    if (res.data.code === 0 && res.data.data) {
      deployUrl.value = res.data.data
      deployModalVisible.value = true
      message.success('部署成功')
    } else {
      message.error('部署失败：' + res.data.message)
    }
  } catch (error) {
    console.error('部署失败：', error)
    message.error('部署失败，请重试')
  } finally {
    deploying.value = false
  }
}

// 在新窗口打开预览
const openInNewTab = () => {
  if (previewUrl.value) {
    window.open(previewUrl.value, '_blank')
  }
}

// 打开部署的网站
const openDeployedSite = () => {
  if (deployUrl.value) {
    window.open(deployUrl.value, '_blank')
  }
}

// iframe加载完成
const onIframeLoad = () => {
  previewReady.value = true
  const iframe = document.querySelector('.preview-iframe') as HTMLIFrameElement
  if (iframe) {
    visualEditor.init(iframe)
    visualEditor.onIframeLoad()
  }
}

// 编辑应用
const editApp = () => {
  if (appInfo.value?.id) {
    router.push(`/app/edit/${appInfo.value.id}`)
  }
}

// 删除应用
const deleteApp = async () => {
  if (!appInfo.value?.id) return

  try {
    const res = await deleteAppApi({ id: appInfo.value.id })
    if (res.data.code === 0) {
      message.success('删除成功')
      appDetailVisible.value = false
      router.push('/')
    } else {
      message.error('删除失败：' + res.data.message)
    }
  } catch (error) {
    console.error('删除失败：', error)
    message.error('删除失败')
  }
}

// 可视化编辑相关函数
const toggleEditMode = () => {
  // 检查 iframe 是否已经加载
  const iframe = document.querySelector('.preview-iframe') as HTMLIFrameElement
  if (!iframe) {
    message.warning('请等待页面加载完成')
    return
  }
  // 确保 visualEditor 已初始化
  if (!previewReady.value) {
    message.warning('请等待页面加载完成')
    return
  }
  const newEditMode = visualEditor.toggleEditMode()
  isEditMode.value = newEditMode
}

const clearSelectedElement = () => {
  selectedElementInfo.value = null
  visualEditor.clearSelection()
}

const getInputPlaceholder = () => {
  if (selectedElementInfo.value) {
    return `正在编辑 ${selectedElementInfo.value.tagName.toLowerCase()} 元素，描述您想要的修改...`
  }
  return '请描述你想生成的网站，越详细效果越好哦'
}

// 页面加载时获取应用信息
onMounted(() => {
  fetchAppInfo()
  fetchQuota()

  // 监听 iframe 消息
  window.addEventListener('message', (event) => {
    visualEditor.handleIframeMessage(event)
  })
})

// 清理资源
onUnmounted(() => {
  disposed = true
  writer?.cancel()
  closeSubscription()
})
</script>

<style scoped>
#appChatPage {
  height: 100vh;
  display: flex;
  flex-direction: column;
  padding: 16px;
  background: #fdfdfd;
}

/* 顶部栏 */
.header-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.code-gen-type-tag {
  font-size: 12px;
}

.app-name {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: #1a1a1a;
}

.header-right {
  display: flex;
  gap: 12px;
}

/* 主要内容区域 */
.main-content {
  flex: 1;
  display: flex;
  gap: 16px;
  padding: 8px;
  overflow: hidden;
}

/* 左侧对话区域 */
.chat-section {
  flex: 2;
  display: flex;
  flex-direction: column;
  background: white;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
  overflow: hidden;
}

.messages-container {
  flex: 0.9;
  padding: 16px;
  overflow-y: auto;
  scroll-behavior: smooth;
}

.message-item {
  margin-bottom: 12px;
}

.user-message {
  display: flex;
  justify-content: flex-end;
  align-items: flex-start;
  gap: 8px;
}

.ai-message {
  display: flex;
  justify-content: flex-start;
  align-items: flex-start;
  gap: 8px;
}

.message-content {
  max-width: 70%;
  padding: 12px 16px;
  border-radius: 12px;
  line-height: 1.5;
  word-wrap: break-word;
}

.user-message .message-content {
  background: #1890ff;
  color: white;
}

.ai-message .message-content {
  background: #f5f5f5;
  color: #1a1a1a;
  padding: 8px 12px;
}

.message-avatar {
  flex-shrink: 0;
}

.loading-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #666;
}

/* 加载更多按钮 */
.load-more-container {
  text-align: center;
  padding: 8px 0;
  margin-bottom: 16px;
}

/* 输入区域 */
.input-container {
  padding: 16px;
  background: white;
}

.quota-bar {
  margin-bottom: 10px;
  padding: 7px 10px;
  border: 1px solid rgba(34, 211, 238, 0.3);
  border-radius: 7px;
  color: #d9f8ff;
  background: rgba(8, 47, 73, 0.58);
  font-size: 13px;
}

.quota-bar.unavailable {
  color: #ffd8a8;
  border-color: rgba(251, 146, 60, 0.45);
  background: rgba(124, 45, 18, 0.45);
}

.input-wrapper {
  position: relative;
}

.input-wrapper .ant-input {
  padding-right: 50px;
}

.input-actions {
  position: absolute;
  bottom: 8px;
  right: 8px;
}

/* 右侧预览区域 */
.preview-section {
  flex: 3;
  display: flex;
  flex-direction: column;
  background: white;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
  overflow: hidden;
}

.preview-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px;
  border-bottom: 1px solid #e8e8e8;
}

.preview-header h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}

.preview-actions {
  display: flex;
  gap: 8px;
}

.preview-content {
  flex: 1;
  position: relative;
  overflow: hidden;
}

.preview-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #666;
}

.placeholder-icon {
  font-size: 48px;
  margin-bottom: 16px;
}

.preview-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #666;
}

.preview-loading p {
  margin-top: 16px;
}

.preview-iframe {
  width: 100%;
  height: 100%;
  border: none;
}

.selected-element-alert {
  margin: 0 16px;
}

/* 响应式设计 */
@media (max-width: 1024px) {
  .main-content {
    flex-direction: column;
  }

  .chat-section,
  .preview-section {
    flex: none;
    height: 50vh;
  }
}

@media (max-width: 768px) {
  .header-bar {
    padding: 12px 16px;
  }

  .app-name {
    font-size: 16px;
  }

  .main-content {
    padding: 8px;
    gap: 8px;
  }

  .message-content {
    max-width: 85%;
  }

  /* 选中元素信息样式 */
  .selected-element-alert {
    margin: 0 16px;
  }

  .selected-element-info {
    line-height: 1.4;
  }

  .element-header {
    margin-bottom: 8px;
  }

  .element-details {
    margin-top: 8px;
  }

  .element-item {
    margin-bottom: 4px;
    font-size: 13px;
  }

  .element-item:last-child {
    margin-bottom: 0;
  }

  .element-tag {
    font-family: 'Monaco', 'Menlo', monospace;
    font-size: 14px;
    font-weight: 600;
    color: #007bff;
  }

  .element-id {
    color: #28a745;
    margin-left: 4px;
  }

  .element-class {
    color: #ffc107;
    margin-left: 4px;
  }

  .element-selector-code {
    font-family: 'Monaco', 'Menlo', monospace;
    background: #f6f8fa;
    padding: 2px 4px;
    border-radius: 3px;
    font-size: 12px;
    color: #d73a49;
    border: 1px solid #e1e4e8;
  }

  /* 编辑模式按钮样式 */
  .edit-mode-active {
    background-color: #52c41a !important;
    border-color: #52c41a !important;
    color: white !important;
  }

  .edit-mode-active:hover {
    background-color: #73d13d !important;
    border-color: #73d13d !important;
  }
}

#appChatPage {
  min-height: calc(100vh - 64px);
  color: var(--console-text);
  background:
    radial-gradient(circle at 18% 0%, rgba(34, 211, 238, 0.12), transparent 30%),
    radial-gradient(circle at 86% 14%, rgba(37, 99, 235, 0.14), transparent 32%),
    linear-gradient(180deg, rgba(7, 11, 19, 0.98), rgba(4, 7, 13, 1));
}

.header-bar {
  margin-bottom: 10px;
  border: 1px solid rgba(34, 211, 238, 0.16);
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.78);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.app-name,
.preview-header h3 {
  color: var(--console-text);
}

.main-content {
  padding: 0;
}

.chat-section,
.preview-section {
  border: 1px solid rgba(34, 211, 238, 0.16);
  border-radius: 8px;
  background:
    linear-gradient(180deg, rgba(15, 23, 42, 0.92), rgba(2, 6, 23, 0.9)),
    linear-gradient(135deg, rgba(34, 211, 238, 0.08), transparent 42%);
  box-shadow: var(--console-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.messages-container {
  scrollbar-color: rgba(34, 211, 238, 0.38) rgba(15, 23, 42, 0.72);
}

.user-message .message-content {
  color: #e0f2fe;
  background: linear-gradient(135deg, #0284c7, #2563eb);
  box-shadow: 0 10px 24px rgba(37, 99, 235, 0.18);
}

.ai-message .message-content {
  color: var(--console-text);
  border: 1px solid rgba(148, 163, 184, 0.16);
  background: rgba(15, 23, 42, 0.82);
}

.loading-indicator,
.preview-placeholder,
.preview-loading {
  color: var(--console-text-soft);
}

.input-container {
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  background: rgba(2, 6, 23, 0.64);
}

.input-wrapper :deep(.ant-input) {
  border-radius: 8px;
  background: rgba(2, 6, 23, 0.76) !important;
}

.preview-header {
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
  background: rgba(2, 6, 23, 0.5);
}

.preview-content {
  background:
    linear-gradient(45deg, rgba(34, 211, 238, 0.04) 25%, transparent 25%),
    linear-gradient(-45deg, rgba(34, 211, 238, 0.04) 25%, transparent 25%),
    #020617;
  background-size: 28px 28px;
}

.preview-iframe {
  background: #fff;
}

.selected-element-alert {
  color: #e6f7ff;
  border-color: rgba(34, 211, 238, 0.52);
  background: rgba(8, 47, 73, 0.78);
  box-shadow: inset 0 1px 0 rgba(186, 230, 253, 0.08);
}

.selected-element-alert :deep(.ant-alert-message) {
  width: 100%;
  color: #e6f7ff;
}

.selected-element-alert :deep(.ant-alert-close-icon) {
  color: #bae6fd;
}

.selected-element-alert :deep(.ant-alert-close-icon:hover) {
  color: #ffffff;
}

.selected-element-info,
.element-details {
  color: #dbeafe;
}

.element-tag {
  color: #67e8f9;
}

.element-id {
  color: #86efac;
}

.element-class {
  color: #fde68a;
}

.element-selector-code {
  color: #f8fafc;
  border: 1px solid rgba(125, 211, 252, 0.3);
  background: rgba(2, 6, 23, 0.68);
}

.header-right :deep(.ant-btn-default) {
  color: #e0f2fe;
  border-color: rgba(125, 211, 252, 0.62);
  background:
    linear-gradient(180deg, rgba(15, 23, 42, 0.86), rgba(8, 47, 73, 0.38)),
    rgba(15, 23, 42, 0.72);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
}

.header-right :deep(.ant-btn-default:hover) {
  color: #ffffff;
  border-color: var(--console-cyan);
  background:
    linear-gradient(180deg, rgba(14, 116, 144, 0.42), rgba(8, 47, 73, 0.52)),
    rgba(15, 23, 42, 0.84);
}

.header-right :deep(.ant-btn-primary.ant-btn-background-ghost) {
  color: #e0f2fe;
  border-color: rgba(125, 211, 252, 0.82);
  background: rgba(14, 116, 144, 0.26);
}

.header-right :deep(.ant-btn-primary.ant-btn-background-ghost:hover) {
  color: #ffffff;
  border-color: var(--console-cyan);
  background: rgba(8, 145, 178, 0.42);
}

.header-right :deep(.ant-btn-primary.ant-btn-background-ghost[disabled]),
.header-right :deep(.ant-btn-primary.ant-btn-background-ghost[disabled]:hover) {
  color: rgba(226, 232, 240, 0.48);
  border-color: rgba(148, 163, 184, 0.26);
  background: rgba(15, 23, 42, 0.42);
}
</style>
