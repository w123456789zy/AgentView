import { ref, triggerRef } from 'vue'
import { chatAPI } from '@/api'
import type { ChatMessage, ToolCall, RenderBlock } from '@/types/chat'

export interface UseChatStreamOptions {
  onFileChanged?: (filePath: string) => void
  onPreviewReady?: (data: { type: string; path?: string }) => void
}

export function useChatStream(options: UseChatStreamOptions = {}) {
  const messages = ref<ChatMessage[]>([])
  const isStreaming = ref(false)
  const eventTick = ref(0)
  let currentProjectId: number | null = null
  let abortController: AbortController | null = null

  let currentAssistant: ChatMessage | null = null
  // Ordered render blocks for chronological display
  let blocks: RenderBlock[] = []
  // Map tool_call_id -> ToolCall for quick lookup
  let toolCallMap: Map<string, ToolCall> = new Map()
  // Current text block being streamed
  let currentTextBlock: RenderBlock | null = null

  function addMessage(msg: ChatMessage) {
    messages.value.push(msg)
  }

  /** Add a text block or append to the current one */
  function appendText(seq: number, text: string) {
    if (!currentTextBlock || currentTextBlock.type !== 'text') {
      currentTextBlock = { seq, type: 'text', text: '' }
      blocks.push(currentTextBlock)
    }
    currentTextBlock.text += text
    if (currentAssistant) {
      currentAssistant.content = blocks
        .filter(b => b.type === 'text')
        .map(b => b.text)
        .join('')
      currentAssistant.blocks = blocks
    }
  }

  async function sendMessage(projectId: number, content: string): Promise<void> {
    const userMsg: ChatMessage = {
      id: Date.now().toString(),
      role: 'user',
      content,
      timestamp: Date.now(),
    }
    addMessage(userMsg)

    currentAssistant = {
      id: (Date.now() + 1).toString(),
      role: 'assistant',
      content: '',
      toolCalls: [],
      blocks: [],
      timestamp: Date.now(),
    }
    addMessage(currentAssistant)

    // Reset state
    isStreaming.value = true
    eventTick.value = 0
    blocks = []
    toolCallMap = new Map()
    currentTextBlock = null
    currentProjectId = projectId
    abortController = new AbortController()

    const token = localStorage.getItem('agentview_token')
    try {
      const response = await fetch('/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ project_id: projectId, message: content }),
        signal: abortController.signal,
      })

      const reader = response.body?.getReader()
      if (!reader) {
        isStreaming.value = false
        return
      }

      const decoder = new TextDecoder()
      let buffer = ''
      let currentEventType = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEventType = line.slice(7).trim()
            continue
          }
          if (line.startsWith('data: ')) {
            const data = line.slice(6)
            handleSSEEvent(currentEventType, data)
            currentEventType = ''
          }
        }
      }
    } catch (err: any) {
      if (err.name !== 'AbortError') {
        console.error('SSE error:', err)
      }
    } finally {
      isStreaming.value = false
      abortController = null
    }
  }

  async function connectBackgroundEvents(projectId: number) {
    /** Connect to the dedicated SSE endpoint for background tool completions. */
    if (!projectId) return
    isStreaming.value = true
    currentProjectId = projectId
    abortController = new AbortController()

    const token = localStorage.getItem('agentview_token')
    try {
      const response = await fetch(`/chat/events?project_id=${projectId}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: abortController.signal,
      })
      const reader = response.body?.getReader()
      if (!reader) {
        isStreaming.value = false
        return
      }

      const decoder = new TextDecoder()
      let buffer = ''
      let currentEventType = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEventType = line.slice(7).trim()
            continue
          }
          if (line.startsWith('data: ')) {
            const data = line.slice(6)
            handleSSEEvent(currentEventType, data)
            currentEventType = ''
          }
        }
      }
    } catch (err: any) {
      if (err.name !== 'AbortError') {
        console.error('Background SSE error:', err)
      }
    } finally {
      isStreaming.value = false
      abortController = null
    }
  }

  async function stopMessage() {
    // Cancel the fetch on frontend side
    if (abortController) {
      abortController.abort()
      abortController = null
    }
    // Tell backend to stop the agent loop
    if (currentProjectId) {
      try {
        await chatAPI.stop(currentProjectId)
      } catch {
        // ignore
      }
    }
    // Mark all running tools as stopped
    if (currentAssistant && currentAssistant.toolCalls) {
      currentAssistant.toolCalls = currentAssistant.toolCalls.map(tc =>
        tc.status === 'running'
          ? { ...tc, status: 'stopped' as const, result: (tc.result || '') + '\n\n[已停止]' }
          : tc
      )
      if (currentAssistant.blocks) {
        currentAssistant.blocks = currentAssistant.blocks.map(b => {
          if (b.type === 'tool' && b.toolCall?.status === 'running') {
            return {
              ...b,
              toolCall: {
                ...b.toolCall,
                status: 'stopped' as const,
                result: (b.toolCall.result || '') + '\n\n[已停止]',
              },
            }
          }
          return b
        })
      }
    }
    eventTick.value++
    isStreaming.value = false
  }



  function handleSSEEvent(eventType: string, data: string) {
    try {
      const parsed = JSON.parse(data)
      if (!parsed) return

      switch (eventType) {
        case 'thinking':
          handleThinking(parsed)
          break
        case 'token':
          handleToken(parsed)
          break
        case 'tool_call_start':
          handleToolCallStart(parsed)
          break
        case 'tool_call':
          handleToolCall(parsed)
          break
        case 'tool_result':
          handleToolResult(parsed)
          break
        case 'tool_result_end':
          handleToolResultEnd(parsed)
          break
        case 'file_changed':
          handleFileChanged(data)
          break
        case 'preview_ready':
          handlePreviewReady(data)
          break
        case 'done':
          handleDone()
          break
        case 'tool_call_finish':
          handleToolCallFinish(parsed)
          break
        case 'terminal_output':
          handleTerminalOutput(parsed)
          break
        case 'error':
          handleError(parsed)
          break
      }
    } catch {
      // Ignore parse errors
    }

    // Force Vue reactivity update
    eventTick.value++
    if (currentAssistant) {
      currentAssistant.blocks = [...blocks]
      triggerRef(messages)
    }
  }

  function handleToolCallFinish(parsed: any) {
    // Background tool finished — update its card and optionally refresh file tree
    if (!parsed || !currentAssistant) return
    const toolCallId = parsed.tool_call_id || parsed.bg_id
    const result = parsed.result || ''
    const status = parsed.status === 'success' ? 'success' : 'error'
    // Update in current assistant blocks
    if (currentAssistant.blocks) {
      currentAssistant.blocks = currentAssistant.blocks.map(b => {
        if (b.type === 'tool' && b.toolCall && (b.toolCall.id === toolCallId || b.toolCall.name === parsed.tool_name)) {
          return {
            ...b,
            toolCall: { ...b.toolCall, result, status },
          }
        }
        return b
      })
    }
    if (currentAssistant.toolCalls) {
      currentAssistant.toolCalls = currentAssistant.toolCalls.map(tc =>
        tc.id === toolCallId || tc.name === parsed.tool_name
          ? { ...tc, result, status }
          : tc
      )
    }
  }

  function handleThinking(parsed: any) {
    if (!parsed?.content || !currentAssistant) return
    if (!currentAssistant.thinking) currentAssistant.thinking = ''
    currentAssistant.thinking += parsed.content
  }

  function handleToken(parsed: any) {
    if (!parsed?.content || !currentAssistant) return
    appendText(parsed.seq, parsed.content)
  }

  function handleToolCallStart(parsed: any) {
    if (!parsed?.name || !currentAssistant) return
    // Close any open text block
    currentTextBlock = null

    const tc: ToolCall = {
      id: parsed.id || `tc_${parsed.seq}`,
      name: parsed.name,
      arguments: {},
      status: 'running',
      result: '',
    }
    toolCallMap.set(tc.id, tc)
    currentAssistant.toolCalls = currentAssistant.toolCalls || []
    currentAssistant.toolCalls.push(tc)
    blocks.push({ seq: parsed.seq, type: 'tool', toolCall: tc })
  }

  function handleToolCall(parsed: any) {
    if (!parsed?.id) return
    const tc = toolCallMap.get(parsed.id)
    if (tc) {
      // Replace to trigger Vue reactivity
      const updated: ToolCall = { ...tc, arguments: parsed.arguments || {} }
      toolCallMap.set(parsed.id, updated)
      _replaceToolInBlocks(parsed.id, updated)
    }
  }

  function handleTerminalOutput(parsed: any) {
    // Terminal output is pushed as real-time text to the running tool card.
    // It does NOT create a new block — it appends to the existing tool's result.
    if (!parsed?.session_id || !currentAssistant) return
    const text = parsed.text || ''

    // Find the running check_terminal tool with matching session_id
    // Note: start_terminal doesn't have session_id in args yet, so we match
    // by checking if any running check_terminal has the session_id in its args
    let targetTc: ToolCall | undefined
    for (const [id, tc] of toolCallMap) {
      if (tc.status === 'running' && (tc.name === 'check_terminal' || tc.name === 'AgentViewCheckTerminal')) {
        // Check if this tool's arguments contain the matching session_id
        const args = tc.arguments as Record<string, unknown>
        if (args?.session_id === parsed.session_id) {
          targetTc = tc
          break
        }
      }
    }
    if (!targetTc) return
    const updated: ToolCall = {
      ...targetTc,
      result: (targetTc.result || '') + text,
    }
    toolCallMap.set(targetTc.id, updated)
    _replaceToolInBlocks(targetTc.id, updated)
  }

  function handleToolResult(parsed: any) {
    // Streaming tool result — append text to the running tool card
    if (!parsed?.id || !currentAssistant) return
    let oldTc = toolCallMap.get(parsed.id)
    if (!oldTc && parsed.name) {
      for (const [id, tc] of toolCallMap) {
        if (tc.name === parsed.name && tc.status === 'running') {
          oldTc = tc
          toolCallMap.set(parsed.id, tc)
          toolCallMap.delete(id)
          break
        }
      }
    }
    if (!oldTc) return
    const updated: ToolCall = {
      ...oldTc,
      result: (oldTc.result || '') + (parsed.result || ''),
    }
    toolCallMap.set(parsed.id, updated)
    _replaceToolInBlocks(parsed.id, updated)
  }

  function handleToolResultEnd(parsed: any) {
    if (!parsed?.id || !currentAssistant) return
    let oldTc = toolCallMap.get(parsed.id)
    // Fallback: try to find by name if ID doesn't match
    if (!oldTc && parsed.name) {
      for (const [id, tc] of toolCallMap) {
        if (tc.name === parsed.name && tc.status === 'running') {
          oldTc = tc
          // Remap the id
          toolCallMap.set(parsed.id, tc)
          toolCallMap.delete(id)
          break
        }
      }
    }
    if (!oldTc) return
    // Create a new object to trigger Vue reactivity
    const updated: ToolCall = {
      ...oldTc,
      result: parsed.result || '',
      status: parsed.status || 'success',
    }
    toolCallMap.set(parsed.id, updated)
    _replaceToolInBlocks(parsed.id, updated)
    // Also update toolCalls array
    if (currentAssistant.toolCalls) {
      currentAssistant.toolCalls = currentAssistant.toolCalls.map(t =>
        t.id === parsed.id || t.id === oldTc.id ? updated : t
      )
    }
  }

  /** Replace a ToolCall in the blocks array (creates new refs for Vue reactivity) */
  function _replaceToolInBlocks(toolId: string, updated: ToolCall) {
    // Try exact match first, then fallback to matching by name for running tools
    let idx = blocks.findIndex(b => b.type === 'tool' && b.toolCall?.id === toolId)
    if (idx < 0) {
      idx = blocks.findIndex(
        b => b.type === 'tool' && b.toolCall?.name === updated.name && b.toolCall?.status === 'running'
      )
    }
    if (idx >= 0) {
      blocks[idx] = { ...blocks[idx], toolCall: updated }
    }
    if (currentAssistant) {
      currentAssistant.blocks = [...blocks]
    }
  }

  function handleFileChanged(data: string) {
    try {
      const parsed = JSON.parse(data)
      if (parsed?.path && options.onFileChanged) {
        options.onFileChanged(parsed.path)
      }
    } catch {
      // Ignore
    }
  }

  function handlePreviewReady(data: string) {
    try {
      const parsed = JSON.parse(data)
      if (options.onPreviewReady) {
        options.onPreviewReady(parsed)
      }
    } catch {
      // Ignore
    }
  }

  function handleDone() {
    currentTextBlock = null
  }

  function handleError(parsed: any) {
    const errorMsg = `⚠️ 错误: ${parsed?.message || '未知错误'}`
    if (currentAssistant) {
      appendText(999999, errorMsg)
    }
  }

  function loadHistory(loadedMessages: any[]) {
    const normalized: ChatMessage[] = []
    for (const msg of loadedMessages || []) {
      if (msg.role === 'user') {
        normalized.push({
          id: 'hist-' + Math.random().toString(36).slice(2),
          role: 'user',
          content: msg.content || '',
          timestamp: Date.now(),
        })
      } else if (msg.role === 'assistant') {
        // Build blocks array — preserve chronological order from backend
        const blocks: RenderBlock[] = []
        const toolCalls: ToolCall[] = []

        if (Array.isArray(msg.blocks)) {
          for (const block of msg.blocks) {
            if (block.type === 'tool' && block.name) {
              const tc: ToolCall = {
                id: block.id || `tc_${block.seq}`,
                name: block.name,
                arguments: typeof block.arguments === 'string'
                  ? (() => { try { return JSON.parse(block.arguments) } catch { return {} } })()
                  : (block.arguments || {}),
                status: block.status || 'success',
                result: block.result || '',
              }
              toolCalls.push(tc)
              blocks.push({ seq: block.seq, type: 'tool', toolCall: tc })
            } else if (block.type === 'text' && block.text) {
              blocks.push({ seq: block.seq, type: 'text', text: block.text })
            }
          }
        }

        normalized.push({
          id: 'hist-' + Math.random().toString(36).slice(2),
          role: 'assistant',
          content: msg.content || '',
          toolCalls: toolCalls.length > 0 ? toolCalls : undefined,
          blocks: blocks.length > 0 ? blocks : undefined,
          timestamp: Date.now(),
        })
      }
    }
    messages.value = normalized
  }

  function reset() {
    messages.value = []
    currentAssistant = null
    blocks = []
    toolCallMap = new Map()
    currentTextBlock = null
  }

  return {
    messages,
    isStreaming,
    eventTick,
    sendMessage,
    stopMessage,
    connectBackgroundEvents,
    loadHistory,
    reset,
  }
}
