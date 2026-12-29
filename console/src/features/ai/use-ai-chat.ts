import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { resolveAppCatalogLocale } from '../../shared/i18n/i18n'
import {
    AiApiError,
    ASK_AI_AGENT_ID,
    abortAiChat,
    deleteAiSession,
    fetchAiMessages,
    fetchAiSessions,
    regenerateAiChat,
    streamAiChat,
    updateAiSession,
    type AiMessage,
    type AiModelRef,
    type AiSession,
    type AiUploadAttachment,
} from './ai-api'
import type { AiPageContext } from './ai-page-context'

function mergeAttachmentPreviews(history: AiMessage[], previous: AiMessage[]): AiMessage[] {
    const previews = new Map<string, string>()
    previous.forEach((message) => {
        message.attachments?.forEach((attachment) => {
            if (attachment.previewUrl) {
                previews.set(attachment.name, attachment.previewUrl)
            }
        })
    })
    if (previews.size === 0) {
        return history
    }
    return history.map((message) =>
        message.attachments?.length
            ? {
                ...message,
                attachments: message.attachments.map((attachment) => ({
                    ...attachment,
                    previewUrl: attachment.previewUrl ?? previews.get(attachment.name),
                })),
            }
            : message,
    )
}

type ChatEntry = {
    messages: AiMessage[]
    isStreaming: boolean
}

type StreamHandle = {
    controller: AbortController
    stopped: boolean
}

const EMPTY_MESSAGES: AiMessage[] = []
const EMPTY_ENTRY: ChatEntry = { messages: EMPTY_MESSAGES, isStreaming: false }
const DRAFT_PREFIX = 'draft:'

function isDraftKey(key: string) {
    return key.startsWith(DRAFT_PREFIX)
}

function appendAssistantText(messages: AiMessage[], text: string): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (!last || last.role !== 'assistant') {
        return messages
    }
    next[next.length - 1] = { ...last, text: last.text + text }
    return next
}

function markAssistantError(messages: AiMessage[], code: string): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (!last || last.role !== 'assistant') {
        return messages
    }
    next[next.length - 1] = { ...last, error_code: code }
    return next
}

function finishAssistantStreaming(messages: AiMessage[]): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (last && last.role === 'assistant' && last.streaming) {
        next[next.length - 1] = { ...last, streaming: false }
    }
    return next
}

function replaceAssistantForRegenerate(messages: AiMessage[]): AiMessage[] {
    const next = [...messages]
    let lastUserIndex = -1
    next.forEach((item, index) => {
        if (item.role === 'user') {
            lastUserIndex = index
        }
    })
    if (lastUserIndex >= 0) {
        return [...next.slice(0, lastUserIndex + 1), { role: 'assistant', text: '', streaming: true }]
    }
    return [...next, { role: 'assistant', text: '', streaming: true }]
}

type UseAiChatParams = {
    agentId?: string
    pageContext?: AiPageContext | null
    initialSessionId?: string
}

function sessionStorageKey(agentId: string) {
    return agentId === ASK_AI_AGENT_ID ? 'websoft9:ai-session:global' : `websoft9:ai-session:${agentId}`
}

export function useAiChat({ agentId = ASK_AI_AGENT_ID, pageContext, initialSessionId }: UseAiChatParams) {
    const { i18n } = useTranslation('shell')
    const draftCounterRef = useRef(0)
    const makeDraftKey = useCallback(
        () => `${DRAFT_PREFIX}${Date.now()}:${draftCounterRef.current++}`,
        [],
    )
    const initialSession = initialSessionId?.trim() ?? ''
    const [activeKey, setActiveKeyState] = useState<string>(() => initialSession || makeDraftKey())
    const activeKeyRef = useRef(activeKey)
    const [entries, setEntries] = useState<Record<string, ChatEntry>>({})
    const entriesRef = useRef<Record<string, ChatEntry>>({})
    const streamsRef = useRef<Map<string, StreamHandle>>(new Map())
    const loadRequestRef = useRef(0)
    const [loadingSession, setLoadingSession] = useState(false)
    const [errorCode, setErrorCode] = useState<string | null>(null)
    const [sessions, setSessions] = useState<AiSession[]>([])
    const [sessionsLoading, setSessionsLoading] = useState(false)

    const activateKey = useCallback((key: string) => {
        activeKeyRef.current = key
        setActiveKeyState(key)
    }, [])

    const persistSession = useCallback((value: string | null) => {
        try {
            if (value) {
                window.localStorage.setItem(sessionStorageKey(agentId), value)
            } else {
                window.localStorage.removeItem(sessionStorageKey(agentId))
            }
        } catch {
            // Storage may be unavailable in restricted browser contexts.
        }
    }, [agentId])

    const mutateEntry = useCallback((key: string, updater: (entry: ChatEntry) => ChatEntry) => {
        const current = entriesRef.current[key] ?? EMPTY_ENTRY
        const nextEntry = updater(current)
        const nextEntries = { ...entriesRef.current, [key]: nextEntry }
        entriesRef.current = nextEntries
        setEntries(nextEntries)
    }, [])

    const setEntryStreaming = useCallback(
        (key: string, streaming: boolean) => {
            mutateEntry(key, (entry) => ({
                ...entry,
                isStreaming: streaming,
                messages: streaming ? entry.messages : finishAssistantStreaming(entry.messages),
            }))
        },
        [mutateEntry],
    )

    const loadSessions = useCallback(async () => {
        setSessionsLoading(true)
        try {
            const items = await fetchAiSessions({ agentId, limit: 20 })
            setSessions(items)
        } catch {
            // History is optional; keep the current conversation usable.
        } finally {
            setSessionsLoading(false)
        }
    }, [agentId])

    const migrateStreamToSession = useCallback(
        (oldKey: string, newSessionId: string, stream: StreamHandle) => {
            if (oldKey === newSessionId) {
                return
            }
            const oldEntry = entriesRef.current[oldKey] ?? EMPTY_ENTRY
            const nextEntries = { ...entriesRef.current }
            delete nextEntries[oldKey]
            nextEntries[newSessionId] = { messages: oldEntry.messages, isStreaming: true }
            entriesRef.current = nextEntries
            setEntries(nextEntries)
            streamsRef.current.delete(oldKey)
            streamsRef.current.set(newSessionId, stream)
            if (activeKeyRef.current === oldKey) {
                activateKey(newSessionId)
                persistSession(newSessionId)
            }
        },
        [activateKey, persistSession],
    )

    const stop = useCallback(() => {
        const key = activeKeyRef.current
        const stream = streamsRef.current.get(key)
        if (!stream) {
            return
        }
        stream.stopped = true
        if (!isDraftKey(key)) {
            void abortAiChat(key).catch(() => undefined)
        }
        stream.controller.abort()
    }, [])

    const sendMessage = useCallback(
        async (text: string, attachments: AiUploadAttachment[] = [], model?: AiModelRef | null) => {
            const trimmed = text.trim()
            if (!trimmed && attachments.length === 0) {
                return
            }
            const initialKey = activeKeyRef.current
            if (entriesRef.current[initialKey]?.isStreaming) {
                return
            }
            const optimisticAttachments = attachments.length
                ? attachments.map((attachment) => ({
                    name: attachment.name,
                    mime: attachment.mime,
                    previewUrl: attachment.mime.startsWith('image/') ? attachment.uri : undefined,
                }))
                : undefined
            const controller = new AbortController()
            const stream: StreamHandle = { controller, stopped: false }
            streamsRef.current.set(initialKey, stream)
            let streamKey = initialKey
            setErrorCode(null)
            mutateEntry(initialKey, (entry) => ({
                ...entry,
                isStreaming: true,
                messages: [
                    ...entry.messages,
                    {
                        role: 'user',
                        text: trimmed,
                        ...(optimisticAttachments ? { attachments: optimisticAttachments } : {}),
                    },
                    { role: 'assistant', text: '', streaming: true },
                ],
            }))

            const isCurrent = () => streamsRef.current.get(streamKey) === stream
            const handleSessionEvent = (sessionId: string) => {
                if (streamKey === sessionId) {
                    return
                }
                const oldKey = streamKey
                migrateStreamToSession(oldKey, sessionId, stream)
                streamKey = sessionId
                void loadSessions()
            }

            try {
                const headerSessionId = await streamAiChat(
                    {
                        session_id: isDraftKey(streamKey) ? undefined : streamKey,
                        agent_id: agentId,
                        message: trimmed,
                        locale: resolveAppCatalogLocale(i18n.resolvedLanguage ?? i18n.language),
                        provider_id: model?.provider_id,
                        model_id: model?.id,
                        variant: model?.variant,
                        page_context: pageContext ? { ...pageContext } : undefined,
                        files: attachments.length
                            ? attachments.map((attachment) => ({ uri: attachment.uri, name: attachment.name }))
                            : undefined,
                    },
                    (event, data) => {
                        if (!isCurrent()) {
                            return
                        }
                        if (event === 'session' && typeof data.session_id === 'string') {
                            handleSessionEvent(data.session_id)
                            return
                        }
                        if (event === 'delta' && typeof data.text === 'string') {
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: appendAssistantText(entry.messages, data.text as string),
                            }))
                            return
                        }
                        if (event === 'error') {
                            const code = typeof data.code === 'string' ? data.code : 'AI_ERROR'
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: markAssistantError(entry.messages, code),
                            }))
                        }
                    },
                    controller.signal,
                )
                if (!isCurrent()) {
                    return
                }
                if (isDraftKey(streamKey) && headerSessionId) {
                    handleSessionEvent(headerSessionId)
                }
                if (!isDraftKey(streamKey) && !stream.stopped) {
                    try {
                        const history = await fetchAiMessages(streamKey)
                        if (isCurrent() && history.some((message) => message.role === 'assistant')) {
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: mergeAttachmentPreviews(history, entry.messages),
                            }))
                        }
                    } catch {
                        // Keep the streamed answer if the history refresh fails.
                    }
                }
            } catch (error) {
                if (!isCurrent()) {
                    return
                }
                const code =
                    controller.signal.aborted || stream.stopped
                        ? 'AI_ABORTED'
                        : error instanceof AiApiError
                            ? error.code ?? 'AI_ERROR'
                            : 'AI_ERROR'
                mutateEntry(streamKey, (entry) => ({
                    ...entry,
                    messages: markAssistantError(entry.messages, code),
                }))
            } finally {
                if (isCurrent()) {
                    streamsRef.current.delete(streamKey)
                    setEntryStreaming(streamKey, false)
                }
            }
        },
        [
            agentId,
            i18n.language,
            i18n.resolvedLanguage,
            loadSessions,
            migrateStreamToSession,
            mutateEntry,
            pageContext,
            setEntryStreaming,
        ],
    )

    const regenerate = useCallback(async (model?: AiModelRef | null) => {
        const targetKey = activeKeyRef.current
        if (isDraftKey(targetKey) || entriesRef.current[targetKey]?.isStreaming) {
            return
        }
        const controller = new AbortController()
        const stream: StreamHandle = { controller, stopped: false }
        streamsRef.current.set(targetKey, stream)
        setErrorCode(null)
        mutateEntry(targetKey, (entry) => ({
            ...entry,
            isStreaming: true,
            messages: replaceAssistantForRegenerate(entry.messages),
        }))
        const isCurrent = () => streamsRef.current.get(targetKey) === stream
        try {
            await regenerateAiChat(
                targetKey,
                {
                    locale: resolveAppCatalogLocale(i18n.resolvedLanguage ?? i18n.language),
                    provider_id: model?.provider_id,
                    model_id: model?.id,
                    variant: model?.variant,
                    page_context: pageContext ? { ...pageContext } : undefined,
                },
                (event, data) => {
                    if (!isCurrent()) {
                        return
                    }
                    if (event === 'delta' && typeof data.text === 'string') {
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: appendAssistantText(entry.messages, data.text as string),
                        }))
                        return
                    }
                    if (event === 'error') {
                        const code = typeof data.code === 'string' ? data.code : 'AI_ERROR'
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: markAssistantError(entry.messages, code),
                        }))
                    }
                },
                controller.signal,
            )
            if (!isCurrent()) {
                return
            }
            if (!stream.stopped) {
                try {
                    const history = await fetchAiMessages(targetKey)
                    if (isCurrent() && history.some((message) => message.role === 'assistant')) {
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: mergeAttachmentPreviews(history, entry.messages),
                        }))
                    }
                } catch {
                    // Keep the streamed answer if the history refresh fails.
                }
            }
        } catch (error) {
            if (!isCurrent()) {
                return
            }
            const code =
                controller.signal.aborted || stream.stopped
                    ? 'AI_ABORTED'
                    : error instanceof AiApiError
                        ? error.code ?? 'AI_ERROR'
                        : 'AI_ERROR'
            mutateEntry(targetKey, (entry) => ({
                ...entry,
                messages: markAssistantError(entry.messages, code),
            }))
        } finally {
            if (isCurrent()) {
                streamsRef.current.delete(targetKey)
                setEntryStreaming(targetKey, false)
            }
        }
    }, [i18n.language, i18n.resolvedLanguage, mutateEntry, pageContext, setEntryStreaming])

    const newChat = useCallback(() => {
        loadRequestRef.current += 1
        activateKey(makeDraftKey())
        persistSession(null)
        setErrorCode(null)
        setLoadingSession(false)
    }, [activateKey, makeDraftKey, persistSession])

    const loadSession = useCallback(
        async (targetSessionId: string) => {
            loadRequestRef.current += 1
            const requestId = loadRequestRef.current
            activateKey(targetSessionId)
            persistSession(targetSessionId)
            setErrorCode(null)
            setLoadingSession(false)
            if (streamsRef.current.has(targetSessionId)) {
                return
            }
            if ((entriesRef.current[targetSessionId]?.messages.length ?? 0) > 0) {
                return
            }
            setLoadingSession(true)
            try {
                const history = await fetchAiMessages(targetSessionId)
                mutateEntry(targetSessionId, () => ({
                    messages: history,
                    isStreaming: streamsRef.current.has(targetSessionId),
                }))
            } catch (error) {
                if (loadRequestRef.current === requestId) {
                    setErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
                }
            } finally {
                if (loadRequestRef.current === requestId) {
                    setLoadingSession(false)
                }
            }
        },
        [activateKey, mutateEntry, persistSession],
    )

    useEffect(() => {
        let stored: string | null = initialSession || null
        if (!stored) {
            try {
                stored = window.localStorage.getItem(sessionStorageKey(agentId))
            } catch {
                stored = null
            }
        }
        if (!stored) {
            return
        }
        if (initialSession) {
            persistSession(initialSession)
        }
        const requestId = ++loadRequestRef.current
        activateKey(stored)
        setLoadingSession(true)
        fetchAiMessages(stored)
            .then((history) => {
                mutateEntry(stored, () => ({ messages: history, isStreaming: streamsRef.current.has(stored) }))
            })
            .catch(() => {
                try {
                    window.localStorage.removeItem(sessionStorageKey(agentId))
                } catch {
                    // Ignore storage failures.
                }
                if (activeKeyRef.current === stored) {
                    activateKey(makeDraftKey())
                }
            })
            .finally(() => {
                if (loadRequestRef.current === requestId) {
                    setLoadingSession(false)
                }
            })
    }, [activateKey, agentId, initialSession, makeDraftKey, mutateEntry, persistSession])

    useEffect(
        () => () => {
            streamsRef.current.forEach((stream, key) => {
                stream.stopped = true
                stream.controller.abort()
                if (!isDraftKey(key)) {
                    void abortAiChat(key).catch(() => undefined)
                }
            })
            streamsRef.current.clear()
        },
        [],
    )

    const updateSession = useCallback(
        async (targetSessionId: string, updates: { title?: string; pinned?: boolean }) => {
            const updated = await updateAiSession(targetSessionId, updates)
            setSessions((previous) =>
                previous
                    .map((item) => (item.id === targetSessionId ? { ...item, ...updated } : item))
                    .sort((a, b) => {
                        if (Boolean(a.pinned) !== Boolean(b.pinned)) {
                            return a.pinned ? -1 : 1
                        }
                        return (b.updated_at || '').localeCompare(a.updated_at || '')
                    }),
            )
            return updated
        },
        [],
    )

    const clearDeletedSessions = useCallback(
        (deleted: Set<string>) => {
            const nextEntries = { ...entriesRef.current }
            let entriesChanged = false
            deleted.forEach((id) => {
                const stream = streamsRef.current.get(id)
                if (stream) {
                    stream.stopped = true
                    stream.controller.abort()
                    if (!isDraftKey(id)) {
                        void abortAiChat(id).catch(() => undefined)
                    }
                    streamsRef.current.delete(id)
                }
                if (id in nextEntries) {
                    delete nextEntries[id]
                    entriesChanged = true
                }
            })
            if (entriesChanged) {
                entriesRef.current = nextEntries
                setEntries(nextEntries)
            }
            setSessions((previous) => previous.filter((item) => !deleted.has(item.id)))
            if (deleted.has(activeKeyRef.current)) {
                loadRequestRef.current += 1
                activateKey(makeDraftKey())
                persistSession(null)
                setErrorCode(null)
                setLoadingSession(false)
            }
        },
        [activateKey, makeDraftKey, persistSession],
    )

    const deleteSession = useCallback(
        async (targetSessionId: string) => {
            await deleteAiSession(targetSessionId)
            clearDeletedSessions(new Set([targetSessionId]))
        },
        [clearDeletedSessions],
    )

    const deleteSessions = useCallback(
        async (targetSessionIds: string[]) => {
            if (targetSessionIds.length === 0) {
                return
            }
            const results = await Promise.allSettled(targetSessionIds.map((target) => deleteAiSession(target)))
            const deleted = new Set(
                targetSessionIds.filter((_, index) => results[index]?.status === 'fulfilled'),
            )
            if (deleted.size > 0) {
                clearDeletedSessions(deleted)
            }
            const failed = results.find((result): result is PromiseRejectedResult => result.status === 'rejected')
            if (failed) {
                throw failed.reason
            }
        },
        [clearDeletedSessions],
    )

    const activeEntry = entries[activeKey] ?? EMPTY_ENTRY
    const sessionId = isDraftKey(activeKey) ? null : activeKey

    return {
        messages: activeEntry.messages,
        sessionId,
        isStreaming: activeEntry.isStreaming,
        loadingSession,
        errorCode,
        sessions,
        sessionsLoading,
        sendMessage,
        stop,
        newChat,
        loadSession,
        loadSessions,
        updateSession,
        deleteSession,
        deleteSessions,
        regenerate,
    }
}
