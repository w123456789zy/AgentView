export interface ToolCall {
  id: string
  name: string
  arguments: Record<string, unknown>
  result?: string
  status: 'pending' | 'running' | 'success' | 'error' | 'stopped'
}

/** A render block: either a tool call or a text segment */
export interface RenderBlock {
  seq: number
  type: 'tool' | 'text'
  toolCall?: ToolCall
  text?: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  thinking?: string
  toolCalls?: ToolCall[]
  /** Ordered render blocks for chronological display */
  blocks?: RenderBlock[]
  timestamp: number
}

export interface SSEEvent {
  type: 'token' | 'thinking' | 'tool_call' | 'tool_result' | 'tool_result_start' | 'tool_call_start' | 'terminal_output' | 'file_changed' | 'preview_ready' | 'done' | 'error' | 'require_confirm'
  data: string
}
