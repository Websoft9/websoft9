import {
    Alert,
    Box,
    Button,
    CircularProgress,
    Divider,
    IconButton,
    InputAdornment,
    ListSubheader,
    Menu,
    MenuItem,
    Popover,
    Stack,
    TextField,
    Tooltip,
    Typography,
} from '@mui/material'
import { Check, ChevronDown, CircleAlert, Copy, EllipsisVertical, FileText, ListChecks, Maximize2, Minimize2, PanelLeftClose, PanelLeftOpen, Pencil, Pin, PinOff, Plus, RotateCcw, Search, Send, Settings, ShieldCheck, Sparkles, Square, Trash2, X, Zap } from 'lucide-react'
import {
    Fragment,
    useCallback,
    useEffect,
    useMemo,
    useRef,
    useState,
    type ChangeEvent,
    type DragEvent,
    type KeyboardEvent,
    type MouseEvent,
} from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { SurfaceDialog } from '../../shared/design-system/standard-surfaces'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { getContentScopeContainer, useContentScopeRect } from '../../shared/hooks/useContentScopeRect'
import {
    AiApiError,
    ASK_AI_AGENT_ID,
    aiErrorMessageKey,
    fetchAiModels,
    type AiModel,
    type AiModelRef,
    type AiSession,
    type AiUploadAttachment,
} from './ai-api'
import type { AiPageContext } from './ai-page-context'
import {
    ATTACHMENT_ACCEPT,
    isSupportedAttachment,
    MAX_ATTACHMENT_COUNT,
    MAX_ATTACHMENT_TOTAL_BYTES,
    readAttachmentFile,
} from './ai-attachments'
import { AiMarkdown } from './ai-markdown'
import { AiPermissionCard } from './ai-permission-card'
import {
    formatRelativeSessionTime,
    formatSessionAbsoluteTime,
    groupSessionsByTime,
    sessionHistoryGroupLabelKey,
} from './ai-session-history'
import { useAiChat } from './use-ai-chat'
import { useAiStatus } from './use-ai-status'

type AiChatProps = {
    agentId?: string
    pageContext?: AiPageContext | null
    initialSessionId?: string
    initialInput?: string | null
    onInitialInputApplied?: () => void
    compact?: boolean
    fullscreen?: boolean
    onClose?: () => void
    onToggleFullscreen?: () => void
    overlayScope?: 'viewport' | 'content'
    onActiveSessionChange?: (sessionId: string | null) => void
}

function selectedModelStorageKey(agentId: string) {
    return agentId === ASK_AI_AGENT_ID ? 'websoft9:ai-model' : `websoft9:ai-model:${agentId}`
}

const GLOBAL_SUGGESTIONS: readonly string[] = [
    'aiAssistant.suggestions.searchBlog',
    'aiAssistant.suggestions.compareApps',
    'aiAssistant.suggestions.searchEcommerce',
    'aiAssistant.suggestions.installChoice',
    'aiAssistant.suggestions.installProgress',
    'aiAssistant.suggestions.manageStatus',
    'aiAssistant.suggestions.globalAttention',
    'aiAssistant.suggestions.manageAppsData',
    'aiAssistant.suggestions.manageAccess',
]

function formatModelName(model: AiModel) {
    const name = model.name.trim()
    if (!model.free) {
        return name
    }
    return name.replace(/\s+free$/i, '').trim() || name
}

const VARIANT_LABEL_KEYS: Record<string, string> = {
    none: 'aiAssistant.variantNone',
    minimal: 'aiAssistant.variantMinimal',
    low: 'aiAssistant.variantLow',
    medium: 'aiAssistant.variantMedium',
    high: 'aiAssistant.variantHigh',
    xhigh: 'aiAssistant.variantXHigh',
    max: 'aiAssistant.variantMax',
}

function formatVariantLabel(variant: string, t: (key: string) => string) {
    const key = VARIANT_LABEL_KEYS[variant]
    if (key) {
        return t(key)
    }
    return variant ? formatFallbackVariant(variant) : ''
}

function formatFallbackVariant(variant: string) {
    return variant.charAt(0).toUpperCase() + variant.slice(1)
}

const MODEL_VARIANTS_STORAGE_KEY = 'websoft9:ai-model-variants'

function readModelVariants(): Record<string, string> {
    try {
        const raw = window.localStorage.getItem(MODEL_VARIANTS_STORAGE_KEY)
        if (!raw) {
            return {}
        }
        const parsed = JSON.parse(raw) as unknown
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
            return {}
        }
        const result: Record<string, string> = {}
        for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
            if (typeof value === 'string' && value.trim()) {
                result[key] = value.trim()
            }
        }
        return result
    } catch {
        return {}
    }
}

function writeModelVariants(variants: Record<string, string>) {
    try {
        window.localStorage.setItem(MODEL_VARIANTS_STORAGE_KEY, JSON.stringify(variants))
    } catch {
        // Storage may be unavailable in restricted browser contexts.
    }
}

export function AiChat({
    agentId = ASK_AI_AGENT_ID,
    pageContext = null,
    initialSessionId,
    initialInput = null,
    onInitialInputApplied,
    compact = false,
    fullscreen = false,
    onClose,
    onToggleFullscreen,
    overlayScope,
    onActiveSessionChange,
}: AiChatProps) {
    const { t, i18n } = useTranslation('shell')
    const navigate = useNavigate()
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const statusQuery = useAiStatus()
    const modelsQuery = useQuery({
        queryKey: ['ai-models', agentId],
        queryFn: () => fetchAiModels(agentId),
        staleTime: 30_000,
        retry: 2,
        retryDelay: 800,
        refetchOnWindowFocus: true,
        refetchInterval: (query) => {
            const data = query.state.data
            if (!data) {
                return false
            }
            const updates = query.state.dataUpdateCount
            if (data.models.length === 0) {
                return updates < 8 ? 1000 : false
            }
            return updates < 4 ? 1000 : false
        },
    })
    const {
        messages,
        permissions,
        permissionMode,
        sessionId,
        isStreaming,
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
        changePermissionMode,
        replyPermission,
    } = useAiChat({ agentId, pageContext, initialSessionId })

    useEffect(() => {
        onActiveSessionChange?.(sessionId)
    }, [onActiveSessionChange, sessionId])

    const [input, setInput] = useState('')
    const appliedInitialInputRef = useRef<string | null>(null)
    useEffect(() => {
        if (!initialInput || appliedInitialInputRef.current === initialInput) {
            return
        }
        appliedInitialInputRef.current = initialInput
        setInput(initialInput)
        onInitialInputApplied?.()
    }, [initialInput, onInitialInputApplied])
    useEffect(() => {
        if (!initialInput) {
            appliedInitialInputRef.current = null
        }
    }, [initialInput])
    const [selectedModel, setSelectedModel] = useState(() => {
        try {
            return window.localStorage.getItem(selectedModelStorageKey(agentId)) ?? ''
        } catch {
            return ''
        }
    })
    const [selectedModelVariants, setSelectedModelVariants] = useState<Record<string, string>>(readModelVariants)
    const [inlineDeleteTargetId, setInlineDeleteTargetId] = useState<string | null>(null)
    const [inlineDeletingId, setInlineDeletingId] = useState<string | null>(null)
    const [sessionMenu, setSessionMenu] = useState<{ anchor: HTMLElement; session: AiSession } | null>(null)
    const [sessionActionErrorCode, setSessionActionErrorCode] = useState<string | null>(null)
    const [renameTarget, setRenameTarget] = useState<AiSession | null>(null)
    const [renameValue, setRenameValue] = useState('')
    const [renamingSession, setRenamingSession] = useState(false)
    const [renameErrorCode, setRenameErrorCode] = useState<string | null>(null)
    const [copiedIndex, setCopiedIndex] = useState<number | null>(null)
    const [historyCollapsed, setHistoryCollapsed] = useState(() => {
        try {
            return window.localStorage.getItem('websoft9:ai-history-collapsed') === '1'
        } catch {
            return false
        }
    })
    const [selectionMode, setSelectionMode] = useState(false)
    const [selectedSessionIds, setSelectedSessionIds] = useState<string[]>([])
    const [batchDeleteOpen, setBatchDeleteOpen] = useState(false)
    const [batchDeleting, setBatchDeleting] = useState(false)
    const [batchDeleteErrorCode, setBatchDeleteErrorCode] = useState<string | null>(null)
    const [attachments, setAttachments] = useState<AiUploadAttachment[]>([])
    const [attachmentError, setAttachmentError] = useState<string | null>(null)
    const [dragActive, setDragActive] = useState(false)
    const [historyAnchor, setHistoryAnchor] = useState<HTMLElement | null>(null)
    const [historyQuery, setHistoryQuery] = useState('')
    const [sidebarQuery, setSidebarQuery] = useState('')
    const [modelMenuAnchor, setModelMenuAnchor] = useState<HTMLElement | null>(null)
    const [modelMenuWidth, setModelMenuWidth] = useState(360)
    const [modelMenuQuery, setModelMenuQuery] = useState('')
    const [permissionMenuAnchor, setPermissionMenuAnchor] = useState<HTMLElement | null>(null)
    const [permissionModeBusy, setPermissionModeBusy] = useState(false)
    const [permissionModeErrorCode, setPermissionModeErrorCode] = useState<string | null>(null)
    const messagesScrollRef = useRef<HTMLDivElement | null>(null)
    const copyTimerRef = useRef<number | null>(null)
    const fileInputRef = useRef<HTMLInputElement | null>(null)
    const contentScopeContainer = getContentScopeContainer()
    const { rect: contentScopeRect } = useContentScopeRect(contentScopeContainer)

    const status = statusQuery.data
    const statusLoading = statusQuery.isLoading
    const available = status?.available ?? false
    const ready = Boolean(status?.available && status.ready)
    const activeSessionTitle = sessions.find((item) => item.id === sessionId)?.title || ''
    const groupedSessions = useMemo(() => {
        const keyword = sidebarQuery.trim().toLowerCase()
        const visible = keyword
            ? sessions.filter((item) => (item.title || '').toLowerCase().includes(keyword))
            : sessions
        return groupSessionsByTime(visible)
    }, [sidebarQuery, sessions])
    const historyDropdownGroups = useMemo(() => {
        const keyword = historyQuery.trim().toLowerCase()
        const visible = keyword
            ? sessions.filter((item) => {
                const title = (item.title || '').toLowerCase()
                return title.includes(keyword)
            })
            : sessions
        return groupSessionsByTime(visible)
    }, [historyQuery, sessions])
    const suggestionKeys = GLOBAL_SUGGESTIONS
    const allModels = modelsQuery.data?.models ?? []
    const models = useMemo(() => allModels.filter((model) => model.enabled), [allModels])
    const modelGroups = useMemo(() => {
        const grouped = new Map<string, { providerId: string; providerName: string; models: AiModel[] }>()
        for (const model of models) {
            const providerName =
                model.provider_id === 'custom'
                    ? t('aiAssistant.settings.customProvider')
                    : model.provider_id === 'opencode'
                        ? 'OpenCode Free'
                        : model.provider_name || model.provider_id
            const existing = grouped.get(model.provider_id)
            if (existing) {
                existing.models.push(model)
            } else {
                grouped.set(model.provider_id, {
                    providerId: model.provider_id,
                    providerName,
                    models: [model],
                })
            }
        }
        return Array.from(grouped.values())
    }, [models, t])
    const modelMenuGroups = useMemo(() => {
        const keyword = modelMenuQuery.trim().toLowerCase()
        if (!keyword) {
            return modelGroups
        }
        return modelGroups
            .map((group) => ({
                ...group,
                models: group.models.filter((model) => {
                    return (
                        model.name.toLowerCase().includes(keyword) ||
                        model.id.toLowerCase().includes(keyword) ||
                        group.providerName.toLowerCase().includes(keyword)
                    )
                }),
            }))
            .filter((group) => group.models.length > 0)
    }, [modelGroups, modelMenuQuery])
    const modelValue = models.some((model) => `${model.provider_id}/${model.id}` === selectedModel)
        ? selectedModel
        : ''
    const selectedModelInfo = models.find((model) => `${model.provider_id}/${model.id}` === modelValue) ?? null
    const activeVariant = useMemo(() => {
        if (!selectedModelInfo) {
            return ''
        }
        const variants = selectedModelInfo.variants ?? []
        if (variants.length === 0) {
            return ''
        }
        const stored = selectedModelVariants[modelValue]
        if (stored && variants.includes(stored)) {
            return stored
        }
        if (selectedModelInfo.default_variant && variants.includes(selectedModelInfo.default_variant)) {
            return selectedModelInfo.default_variant
        }
        return ''
    }, [modelValue, selectedModelInfo, selectedModelVariants])
    const selectedModelLabel = selectedModelInfo
        ? `${formatModelName(selectedModelInfo)}${activeVariant ? ` ${formatVariantLabel(activeVariant, t)}` : ''}`
        : t('aiAssistant.settings.selectModel')
    const selectedModelRef = useMemo<AiModelRef | null>(() => {
        if (!modelValue) {
            return null
        }
        const [providerId, ...rest] = modelValue.split('/')
        const modelId = rest.join('/')
        if (!providerId || !modelId) {
            return null
        }
        return {
            provider_id: providerId,
            id: modelId,
            ...(activeVariant ? { variant: activeVariant } : {}),
        }
    }, [activeVariant, modelValue])
    const canSend = ready && Boolean(selectedModelInfo) && !isStreaming && !loadingSession
    const canSubmit = canSend && (Boolean(input.trim()) || attachments.length > 0)
    const activePermission = permissions[0] ?? null
    const waitingForPermission = activePermission !== null
    const showModelSelector = Boolean(status) && models.length > 0
    const lastAssistantIndex = messages.reduce(
        (last, message, index) => (message.role === 'assistant' ? index : last),
        -1,
    )
    const canRegenerate = Boolean(sessionId && ready && !isStreaming && !loadingSession)
    const allSessionsSelected = sessions.length > 0 && selectedSessionIds.length === sessions.length
    const dialogScope = overlayScope ?? (compact ? 'viewport' : 'content')
    const dialogReady = dialogScope === 'viewport' || Boolean(contentScopeRect)
    const noticeSx = {
        alignItems: 'center',
        backgroundColor: palette.panelBg,
        border: `1px solid ${palette.borderStrong}`,
        borderRadius: 0,
        color: palette.text,
        '& .MuiAlert-icon': { alignItems: 'center', py: 0 },
        '& .MuiAlert-message': { color: palette.text, fontSize: 13, py: 0.5 },
        '& .MuiAlert-action': { alignItems: 'center', pt: 0 },
    }
    const actionButtonSx = {
        backgroundColor: palette.panelBg,
        border: `1px solid ${palette.border}`,
        borderRadius: 0,
        color: palette.subtleText,
        height: 30,
        width: 30,
        '&:hover': {
            backgroundColor: palette.panelHover,
            borderColor: palette.borderStrong,
            color: palette.text,
        },
        '&.Mui-disabled': { borderColor: palette.border, color: palette.placeholderText },
    }
    const compactHeaderIconSx = {
        borderRadius: 0,
        color: palette.subtleText,
        height: 30,
        width: 30,
        '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
        '&.Mui-disabled': { color: palette.placeholderText },
    }
    const composerInputSx = {
        '& .MuiInputBase-root': {
            backgroundColor: 'transparent',
            color: palette.text,
            fontSize: 15,
            lineHeight: 1.7,
            padding: compact ? '12px 12px 4px' : '14px 14px 4px',
            '&:before, &:after': { display: 'none' },
        },
        '& .MuiInputBase-root.Mui-disabled': { backgroundColor: 'transparent', opacity: 0.65 },
        '& .MuiInputBase-input': {
            color: palette.text,
            fontSize: 15,
            lineHeight: 1.7,
            padding: 0,
            WebkitTextFillColor: palette.text,
        },
        '& .MuiInputBase-input::placeholder, & textarea::placeholder': {
            color: `${palette.placeholderText} !important`,
            opacity: '0.72 !important',
            WebkitTextFillColor: palette.placeholderText,
        },
    }
    const modelTriggerSx = {
        alignItems: 'center',
        backgroundColor: 'transparent',
        border: 'none',
        borderRadius: 0,
        boxShadow: 'none',
        color: palette.subtleText,
        display: 'inline-flex',
        fontSize: 13,
        fontWeight: 500,
        height: 32,
        justifyContent: 'flex-start',
        maxWidth: compact ? 220 : 320,
        minWidth: 0,
        px: 1,
        textTransform: 'none',
        '&:hover': { backgroundColor: palette.panelSoft, boxShadow: 'none', color: palette.text },
        '&.Mui-disabled': { backgroundColor: 'transparent', color: palette.placeholderText },
    }
    const permissionModeTriggerSx = {
        ...modelTriggerSx,
        gap: 0.5,
        maxWidth: compact ? 168 : 200,
    }
    const sendButtonSx = {
        backgroundColor: palette.accent,
        border: 'none',
        borderRadius: '6px',
        color: palette.accentContrast,
        height: 30,
        width: 30,
        '&:hover': { backgroundColor: palette.accent, filter: 'brightness(0.94)' },
        '&.Mui-disabled': { backgroundColor: palette.panelSoft, color: palette.placeholderText },
    }
    const stopButtonSx = {
        backgroundColor: palette.panelSoft,
        border: `1px solid ${palette.border}`,
        borderRadius: '6px',
        color: palette.text,
        height: 30,
        width: 30,
        '&:hover': { backgroundColor: palette.panelHover },
    }
    const messageActionSx = {
        borderRadius: 0,
        color: palette.subtleText,
        height: 26,
        width: 26,
        '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
    }
    const sidebarIconSx = {
        borderRadius: 0,
        color: palette.subtleText,
        height: 26,
        width: 26,
        '&:hover': { backgroundColor: palette.panelHover, color: palette.text },
        '&.Mui-disabled': { color: palette.placeholderText },
    }
    const thinScrollbarSx = {
        scrollbarWidth: 'thin' as const,
        '&::-webkit-scrollbar': { height: 6, width: 6 },
        '&::-webkit-scrollbar-thumb': { backgroundColor: palette.borderStrong },
        '&::-webkit-scrollbar-thumb:hover': { backgroundColor: palette.subtleText },
        '&::-webkit-scrollbar-track': { backgroundColor: 'transparent' },
    }
    const renameFieldSx = getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 38 })
    const dialogSx = {
        zIndex: 1800,
        '& .MuiDialog-container': {
            alignItems: 'flex-start',
            justifyContent: 'center',
            px: 0,
            py: 0,
            pt: { xs: 2, md: 3 },
            pb: { xs: 1.5, md: 2.5 },
        },
    }
    const dialogPaperSx = {
        width: { xs: 'min(100%, 440px)', md: 'min(440px, calc(100% - 24px))' },
        maxWidth: 440,
        margin: 0,
    }
    const dialogCancelButtonSx = {
        minWidth: 68,
        borderRadius: 0,
        boxShadow: 'none',
        border: `1px solid ${palette.border}`,
        backgroundColor: palette.actionBg,
        color: palette.subtleText,
        '&:hover': {
            backgroundColor: palette.actionHover,
            color: palette.text,
            boxShadow: 'none',
        },
    }
    const dialogPrimaryButtonSx = {
        minWidth: 68,
        borderRadius: 0,
        boxShadow: 'none',
        backgroundColor: palette.accent,
        color: palette.accentContrast,
        '&:hover': { backgroundColor: palette.accent, filter: 'brightness(0.94)', boxShadow: 'none' },
    }
    const dialogDangerButtonSx = {
        minWidth: 68,
        borderRadius: 0,
        boxShadow: 'none',
        backgroundColor: '#dc2626',
        color: '#ffffff',
        '&:hover': { backgroundColor: '#b91c1c', boxShadow: 'none' },
    }

    const chatTooltipSlotProps = {
        popper: { sx: { zIndex: 2000 } },
        tooltip: { sx: { borderRadius: 0 } },
    }

    useEffect(() => {
        const container = messagesScrollRef.current
        if (!container) {
            return
        }
        container.scrollTop = container.scrollHeight
    }, [messages, isStreaming])

    useEffect(
        () => () => {
            if (copyTimerRef.current !== null) {
                window.clearTimeout(copyTimerRef.current)
            }
        },
        [],
    )

    useEffect(() => {
        const data = modelsQuery.data
        if (!data) {
            return
        }
        const enabledModels = data.models.filter((model) => model.enabled)
        if (enabledModels.length === 0) {
            return
        }
        if (enabledModels.some((model) => `${model.provider_id}/${model.id}` === selectedModel)) {
            return
        }
        const defaultModel = data.default_model
        const nextValue =
            defaultModel &&
                enabledModels.some((model) => model.provider_id === defaultModel.provider_id && model.id === defaultModel.id)
                ? `${defaultModel.provider_id}/${defaultModel.id}`
                : `${enabledModels[0].provider_id}/${enabledModels[0].id}`
        setSelectedModel(nextValue)
        try {
            window.localStorage.setItem(selectedModelStorageKey(agentId), nextValue)
        } catch {
            // Storage may be unavailable in restricted browser contexts.
        }
    }, [agentId, modelsQuery.data, selectedModel])

    useEffect(() => {
        void loadSessions()
    }, [loadSessions])

    useEffect(() => {
        setSelectedSessionIds((previous) => {
            if (previous.length === 0) {
                return previous
            }
            const next = previous.filter((id) => sessions.some((item) => item.id === id))
            return next.length === previous.length ? previous : next
        })
    }, [sessions])

    const handleModelChange = useCallback((value: string) => {
        if (!value) {
            return
        }
        setSelectedModel(value)
        try {
            window.localStorage.setItem(selectedModelStorageKey(agentId), value)
        } catch {
            // Storage may be unavailable in restricted browser contexts.
        }
    }, [agentId])

    const handleVariantChange = useCallback(
        (variant: string) => {
            if (!modelValue) {
                return
            }
            setSelectedModelVariants((previous) => {
                const next = { ...previous, [modelValue]: variant }
                writeModelVariants(next)
                return next
            })
        },
        [modelValue],
    )

    const handlePermissionModeChange = useCallback(
        async (mode: 'ask' | 'auto') => {
            setPermissionMenuAnchor(null)
            if (mode === permissionMode || permissionModeBusy) {
                return
            }
            setPermissionModeBusy(true)
            setPermissionModeErrorCode(null)
            try {
                await changePermissionMode(mode)
            } catch (error) {
                setPermissionModeErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
            } finally {
                setPermissionModeBusy(false)
            }
        },
        [changePermissionMode, permissionMode, permissionModeBusy],
    )

    const permissionModeLabel =
        permissionMode === 'auto'
            ? t('aiAssistant.permissions.modeAutoLabel')
            : t('aiAssistant.permissions.modeAskLabel')

    const handleInlineDelete = useCallback(async (targetId: string) => {
        setInlineDeletingId(targetId)
        setSessionActionErrorCode(null)
        try {
            await deleteSession(targetId)
            setInlineDeleteTargetId(null)
        } catch (error) {
            setSessionActionErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
        } finally {
            setInlineDeletingId(null)
        }
    }, [deleteSession])

    const handleTogglePin = useCallback(async () => {
        if (!sessionMenu) {
            return
        }
        const target = sessionMenu.session
        setSessionMenu(null)
        setSessionActionErrorCode(null)
        try {
            await updateSession(target.id, { pinned: !target.pinned })
        } catch (error) {
            setSessionActionErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
        }
    }, [sessionMenu, updateSession])

    const openRename = useCallback(() => {
        if (!sessionMenu) {
            return
        }
        const target = sessionMenu.session
        setSessionMenu(null)
        setRenameErrorCode(null)
        setRenameValue(target.title || '')
        setRenameTarget(target)
    }, [sessionMenu])

    const handleConfirmRename = useCallback(async () => {
        if (!renameTarget || renamingSession) {
            return
        }
        const title = renameValue.trim()
        if (!title) {
            setRenameErrorCode('AI_INVALID_REQUEST')
            return
        }
        setRenamingSession(true)
        setRenameErrorCode(null)
        try {
            await updateSession(renameTarget.id, { title })
            setRenameTarget(null)
        } catch (error) {
            setRenameErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
        } finally {
            setRenamingSession(false)
        }
    }, [renameTarget, renameValue, renamingSession, updateSession])

    const openDeleteFromMenu = useCallback(() => {
        if (!sessionMenu) {
            return
        }
        const target = sessionMenu.session
        setSessionMenu(null)
        setSessionActionErrorCode(null)
        setInlineDeleteTargetId(target.id)
    }, [sessionMenu])

    const openHistory = useCallback(
        (event: MouseEvent<HTMLElement>) => {
            setHistoryQuery('')
            setHistoryAnchor(event.currentTarget)
            void loadSessions()
        },
        [loadSessions],
    )

    const closeHistory = useCallback(() => {
        setHistoryAnchor(null)
        setInlineDeleteTargetId(null)
    }, [])
    const navigateToSettings = useCallback(
        () => navigate('/settings#ai-assistant'),
        [navigate],
    )

    const toggleHistoryCollapsed = useCallback(() => {
        setHistoryCollapsed((previous) => {
            const next = !previous
            try {
                window.localStorage.setItem('websoft9:ai-history-collapsed', next ? '1' : '0')
            } catch {
                // Storage may be unavailable in restricted browser contexts.
            }
            return next
        })
    }, [])

    const exitSelectionMode = useCallback(() => {
        setSelectionMode(false)
        setSelectedSessionIds([])
    }, [])

    const enterSelectionMode = useCallback(() => {
        setSelectionMode(true)
        setSelectedSessionIds([])
        setSessionMenu(null)
        setSessionActionErrorCode(null)
        setInlineDeleteTargetId(null)
    }, [])

    const toggleSessionSelected = useCallback((targetId: string) => {
        setSelectedSessionIds((previous) =>
            previous.includes(targetId) ? previous.filter((id) => id !== targetId) : [...previous, targetId],
        )
    }, [])

    const toggleSelectAll = useCallback(() => {
        setSelectedSessionIds((previous) =>
            previous.length === sessions.length ? [] : sessions.map((item) => item.id),
        )
    }, [sessions])

    const openBatchDelete = useCallback(() => {
        if (selectedSessionIds.length === 0) {
            return
        }
        setBatchDeleteErrorCode(null)
        setBatchDeleteOpen(true)
    }, [selectedSessionIds.length])

    const closeBatchDelete = useCallback(() => {
        if (batchDeleting) {
            return
        }
        setBatchDeleteOpen(false)
        setBatchDeleteErrorCode(null)
    }, [batchDeleting])

    const handleConfirmBatchDelete = useCallback(async () => {
        if (selectedSessionIds.length === 0) {
            return
        }
        setBatchDeleting(true)
        setBatchDeleteErrorCode(null)
        try {
            await deleteSessions(selectedSessionIds)
            setSelectedSessionIds([])
            setSelectionMode(false)
            setBatchDeleteOpen(false)
        } catch (error) {
            setBatchDeleteErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
        } finally {
            setBatchDeleting(false)
        }
    }, [deleteSessions, selectedSessionIds])

    const handleFilesAdded = useCallback(
        async (fileList: FileList | File[]) => {
            const incoming = Array.from(fileList)
            if (incoming.length === 0) {
                return
            }
            setAttachmentError(null)
            if (incoming.length > MAX_ATTACHMENT_COUNT - attachments.length) {
                setAttachmentError(t('aiAssistant.attachmentTooMany'))
                return
            }
            const invalid = incoming.find((file) => !isSupportedAttachment(file))
            if (invalid) {
                setAttachmentError(`${t('aiAssistant.attachmentUnsupported')}: ${invalid.name}`)
                return
            }
            const currentBytes = attachments.reduce((total, item) => total + item.size, 0)
            const incomingBytes = incoming.reduce((total, file) => total + file.size, 0)
            if (currentBytes + incomingBytes > MAX_ATTACHMENT_TOTAL_BYTES) {
                setAttachmentError(t('aiAssistant.attachmentTooLarge'))
                return
            }
            try {
                const uploaded = await Promise.all(incoming.map((file) => readAttachmentFile(file)))
                setAttachments((previous) => [...previous, ...uploaded])
            } catch {
                setAttachmentError(t('aiAssistant.attachmentReadFailed'))
            }
        },
        [attachments, t],
    )

    const handleFileInputChange = useCallback(
        (event: ChangeEvent<HTMLInputElement>) => {
            if (event.target.files?.length) {
                void handleFilesAdded(event.target.files)
            }
            event.target.value = ''
        },
        [handleFilesAdded],
    )

    const handleComposerDragOver = useCallback((event: DragEvent<HTMLDivElement>) => {
        if (event.dataTransfer?.types?.includes('Files')) {
            event.preventDefault()
            setDragActive(true)
        }
    }, [])

    const handleComposerDrop = useCallback(
        (event: DragEvent<HTMLDivElement>) => {
            event.preventDefault()
            setDragActive(false)
            if (event.dataTransfer?.files?.length) {
                void handleFilesAdded(event.dataTransfer.files)
            }
        },
        [handleFilesAdded],
    )

    const removeAttachment = useCallback((id: string) => {
        setAttachments((previous) => previous.filter((item) => item.id !== id))
        setAttachmentError(null)
    }, [])

    const handleCopyMessage = useCallback(async (text: string, index: number) => {
        try {
            let copied = false
            if (navigator.clipboard?.writeText) {
                try {
                    await navigator.clipboard.writeText(text)
                    copied = true
                } catch {
                    copied = false
                }
            }
            if (!copied) {
                const area = document.createElement('textarea')
                area.value = text
                area.style.position = 'fixed'
                area.style.opacity = '0'
                document.body.appendChild(area)
                area.select()
                document.execCommand('copy')
                document.body.removeChild(area)
            }
            setCopiedIndex(index)
            if (copyTimerRef.current !== null) {
                window.clearTimeout(copyTimerRef.current)
            }
            copyTimerRef.current = window.setTimeout(() => setCopiedIndex(null), 1600)
        } catch {
            // Clipboard may be unavailable in restricted browser contexts.
        }
    }, [])

    const handleSend = useCallback(() => {
        const trimmed = input.trim()
        if ((!trimmed && attachments.length === 0) || !canSend) {
            return
        }
        const text = trimmed || t('aiAssistant.attachmentDefaultPrompt')
        const sendingAttachments = attachments
        setInput('')
        setAttachments([])
        setAttachmentError(null)
        void sendMessage(text, sendingAttachments, selectedModelRef)
    }, [attachments, canSend, input, selectedModelRef, sendMessage, t])

    const handleKeyDown = useCallback(
        (event: KeyboardEvent<HTMLDivElement>) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                handleSend()
            }
        },
        [handleSend],
    )

    const renderSettingsAction = () => (
        <Button
            color="inherit"
            onClick={navigateToSettings}
            size="small"
            sx={{
                border: `1px solid ${palette.borderStrong}`,
                borderRadius: 0,
                color: palette.text,
                fontWeight: 600,
                minHeight: 28,
                px: 1.25,
                whiteSpace: 'nowrap',
                '&:hover': { backgroundColor: palette.panelSoft, borderColor: palette.accent },
            }}
        >
            {t('aiAssistant.goSettings')}
        </Button>
    )

    const renderStatusNotice = () => {
        if (statusLoading) {
            return null
        }
        if (statusQuery.isError || !status) {
            return <Alert action={renderSettingsAction()} severity="warning" variant="outlined" sx={noticeSx}>{t('aiAssistant.unavailable')}</Alert>
        }
        if (!available) {
            return <Alert severity="warning" variant="outlined" sx={noticeSx}>{t('aiAssistant.unavailable')}</Alert>
        }
        if (!ready) {
            return <Alert action={renderSettingsAction()} severity="warning" variant="outlined" sx={noticeSx}>{t('aiAssistant.notReady')}</Alert>
        }
        if (!modelsQuery.isLoading && !modelsQuery.isFetching && !modelsQuery.isError && allModels.length === 0) {
            return <Alert action={renderSettingsAction()} severity="warning" variant="outlined" sx={noticeSx}>{t('aiAssistant.notReady')}</Alert>
        }
        if (!modelsQuery.isLoading && !modelsQuery.isFetching && !modelsQuery.isError && models.length === 0) {
            return <Alert action={renderSettingsAction()} severity="warning" variant="outlined" sx={noticeSx}>{t('aiAssistant.noEnabledModels')}</Alert>
        }
        return null
    }
    const statusNotice = renderStatusNotice()

    const renderDialogHeader = (title: string, onClose: () => void, titleId: string) => (
        <Box
            sx={{
                alignItems: 'center',
                borderBottom: `1px solid ${palette.border}`,
                display: 'flex',
                gap: 1.5,
                px: 2.25,
                py: 1.5,
            }}
        >
            <Typography id={titleId} sx={{ color: palette.text, flex: 1, fontSize: 16, fontWeight: 700, lineHeight: 1.3 }}>
                {title}
            </Typography>
            <IconButton
                aria-label={t('aiAssistant.close')}
                onClick={onClose}
                size="small"
                sx={{
                    backgroundColor: 'transparent',
                    borderRadius: 0,
                    color: palette.subtleText,
                    height: 30,
                    width: 30,
                    '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                }}
            >
                <X size={16} />
            </IconButton>
        </Box>
    )

    const renderInlineDeleteActions = (item: AiSession) => {
        const deleting = inlineDeletingId === item.id
        return (
            <Stack direction="row" spacing={0.25} sx={{ alignItems: 'center', flexShrink: 0 }}>
                <Typography
                    component="span"
                    sx={{ color: palette.subtleText, fontSize: 11.5, lineHeight: 1.2, whiteSpace: 'nowrap' }}
                >
                    {t('aiAssistant.confirmDelete')}
                </Typography>
                <Tooltip title={t('aiAssistant.delete')}>
                    <span>
                        <IconButton
                            aria-label={t('aiAssistant.delete')}
                            disabled={deleting}
                            onClick={(event) => {
                                event.stopPropagation()
                                void handleInlineDelete(item.id)
                            }}
                            size="small"
                            sx={{
                                borderRadius: 0,
                                color: palette.danger,
                                height: 24,
                                p: 0.25,
                                width: 24,
                                '&:hover': { backgroundColor: palette.dangerSoft },
                                '&.Mui-disabled': { color: palette.placeholderText },
                            }}
                        >
                            {deleting ? (
                                <CircularProgress size={12} sx={{ color: palette.danger }} />
                            ) : (
                                <Check size={15} />
                            )}
                        </IconButton>
                    </span>
                </Tooltip>
                <Tooltip title={t('aiAssistant.cancel')}>
                    <span>
                        <IconButton
                            aria-label={t('aiAssistant.cancel')}
                            disabled={deleting}
                            onClick={(event) => {
                                event.stopPropagation()
                                setInlineDeleteTargetId(null)
                            }}
                            size="small"
                            sx={{
                                borderRadius: 0,
                                color: palette.subtleText,
                                height: 24,
                                p: 0.25,
                                width: 24,
                                '&:hover': { backgroundColor: palette.panelHover, color: palette.text },
                            }}
                        >
                            <X size={15} />
                        </IconButton>
                    </span>
                </Tooltip>
            </Stack>
        )
    }

    return (
        <Box
            sx={{
                backgroundColor: palette.panelBg,
                color: palette.text,
                display: 'flex',
                flex: 1,
                height: '100%',
                minHeight: 0,
                minWidth: 0,
                overflow: 'hidden',
                width: '100%',
            }}
        >
            {!compact && !historyCollapsed ? (
                <Box
                    sx={{
                        borderRight: `1px solid ${palette.border}`,
                        display: { xs: 'none', md: 'flex' },
                        flexDirection: 'column',
                        flexShrink: 0,
                        minHeight: 0,
                        width: 264,
                    }}
                >
                    <Box sx={{ flexShrink: 0 }}>
                        <Stack
                            direction="row"
                            spacing={1}
                            sx={{
                                alignItems: 'center',
                                borderBottom: `1px solid ${palette.border}`,
                                flexShrink: 0,
                                height: 46,
                                px: 1.5,
                                py: 0,
                            }}
                        >
                            <Box
                                sx={{
                                    alignItems: 'center',
                                    backgroundColor: palette.accentSoft,
                                    border: `1px solid ${palette.border}`,
                                    borderRadius: 0,
                                    color: palette.accent,
                                    display: 'flex',
                                    flexShrink: 0,
                                    height: 28,
                                    justifyContent: 'center',
                                    width: 28,
                                }}
                            >
                                <Sparkles size={15} />
                            </Box>
                            <Typography sx={{ color: palette.text, fontSize: 14, fontWeight: 700 }}>
                                {t('aiAssistant.chatTitle')}
                            </Typography>
                        </Stack>
                        <Box sx={{ p: 1.5, pb: 1 }}>
                            <Button
                                fullWidth
                                onClick={() => {
                                    if (selectionMode) {
                                        exitSelectionMode()
                                    }
                                    newChat()
                                }}
                                startIcon={<Plus size={15} />}
                                variant="outlined"
                                sx={{
                                    alignItems: 'center',
                                    backgroundColor: palette.panelBg,
                                    borderColor: palette.border,
                                    borderRadius: 0,
                                    boxShadow: 'none',
                                    color: palette.text,
                                    fontSize: 13,
                                    fontWeight: 600,
                                    height: 36,
                                    justifyContent: 'center',
                                    minWidth: 0,
                                    textTransform: 'none',
                                    '&:hover': {
                                        backgroundColor: palette.panelHover,
                                        borderColor: palette.borderStrong,
                                        boxShadow: 'none',
                                    },
                                    '& .MuiButton-startIcon': { marginLeft: 0, marginRight: 0.75 },
                                }}
                            >
                                {t('aiAssistant.newChat')}
                            </Button>
                        </Box>
                    </Box>
                    <Box sx={{ flexShrink: 0, px: 1.5, pb: 1 }}>
                        <TextField
                            fullWidth
                            onChange={(event) => setSidebarQuery(event.target.value)}
                            placeholder={t('aiAssistant.search')}
                            size="small"
                            slotProps={{
                                input: {
                                    startAdornment: (
                                        <InputAdornment position="start">
                                            <Search size={13} style={{ color: palette.subtleText }} />
                                        </InputAdornment>
                                    ),
                                },
                            }}
                            sx={{
                                ...getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 32 }),
                                '& .MuiInputBase-input': { fontSize: 12.5 },
                            }}
                            value={sidebarQuery}
                        />
                    </Box>
                    {selectionMode ? (
                        <Box
                            sx={{
                                alignItems: 'center',
                                display: 'flex',
                                flexShrink: 0,
                                height: 26,
                                justifyContent: 'space-between',
                                pb: 0.5,
                                px: 2,
                            }}
                        >
                            <Typography sx={{ color: palette.text, fontSize: 12.5, fontWeight: 600, lineHeight: 1.2 }}>
                                {t('aiAssistant.selectionTitle')}
                            </Typography>
                        </Box>
                    ) : null}
                    {sessionActionErrorCode ? (
                        <Typography sx={{ color: palette.danger, fontSize: 12, pb: 0.75, px: 2 }}>
                            {t(aiErrorMessageKey(sessionActionErrorCode), {
                                defaultValue: t('aiAssistant.errors.generic'),
                            })}
                        </Typography>
                    ) : null}
                    <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', pb: 1.5, px: 1, ...thinScrollbarSx }}>
                        {sessionsLoading && sessions.length === 0 ? (
                            <Stack
                                direction="row"
                                spacing={0.75}
                                sx={{
                                    alignItems: 'center',
                                    color: palette.subtleText,
                                    fontSize: 12,
                                    px: 1,
                                    py: 1.25,
                                }}
                            >
                                <CircularProgress size={12} sx={{ color: palette.subtleText }} />
                                <Typography component="span" sx={{ fontSize: 'inherit' }}>
                                    {t('aiAssistant.loadingHistory')}
                                </Typography>
                            </Stack>
                        ) : null}
                        {!sessionsLoading && sessions.length === 0 ? (
                            <Typography sx={{ color: palette.subtleText, fontSize: 12.5, px: 1, py: 1.5 }}>
                                {t('aiAssistant.noHistory')}
                            </Typography>
                        ) : null}
                        {!sessionsLoading && sessions.length > 0 && groupedSessions.length === 0 ? (
                            <Typography sx={{ color: palette.subtleText, fontSize: 12.5, px: 1, py: 1.5 }}>
                                {t('aiAssistant.historyNoMatches')}
                            </Typography>
                        ) : null}
                        {groupedSessions.map((group) => (
                            <Box key={group.key}>
                                <Typography
                                    sx={{
                                        color: palette.subtleText,
                                        fontSize: 11,
                                        fontWeight: 700,
                                        letterSpacing: '0.06em',
                                        lineHeight: 1.2,
                                        pb: 0.5,
                                        pt: 1.25,
                                        px: 1.25,
                                        textTransform: 'uppercase',
                                    }}
                                >
                                    {t(sessionHistoryGroupLabelKey(group.key))}
                                </Typography>
                                {group.sessions.map((item) => {
                                    const selected = item.id === sessionId
                                    const checked = selectedSessionIds.includes(item.id)
                                    const relativeTime = formatRelativeSessionTime(
                                        item,
                                        i18n.language,
                                        t('aiAssistant.historyJustNow'),
                                    )
                                    const absoluteTime = formatSessionAbsoluteTime(item, i18n.language)
                                    if (selectionMode) {
                                        return (
                                            <Box
                                                key={item.id}
                                                sx={{
                                                    alignItems: 'center',
                                                    backgroundColor: checked ? palette.accentSoft : 'transparent',
                                                    borderLeft: `2px solid ${checked ? palette.accent : 'transparent'}`,
                                                    display: 'flex',
                                                    minHeight: 36,
                                                    transition: 'background-color 120ms ease',
                                                    '&:hover': { backgroundColor: checked ? palette.accentSoft : palette.panelHover },
                                                }}
                                            >
                                                <Button
                                                    aria-pressed={checked}
                                                    onClick={() => toggleSessionSelected(item.id)}
                                                    sx={{
                                                        borderRadius: 0,
                                                        color: checked ? palette.text : palette.subtleText,
                                                        flex: 1,
                                                        fontSize: 13,
                                                        fontWeight: checked ? 600 : 500,
                                                        justifyContent: 'flex-start',
                                                        lineHeight: 1.4,
                                                        minHeight: 36,
                                                        minWidth: 0,
                                                        px: 1.25,
                                                        py: 0.75,
                                                        textAlign: 'left',
                                                        textTransform: 'none',
                                                        '&:hover': { backgroundColor: 'transparent' },
                                                    }}
                                                    title={item.title || t('aiAssistant.newChat')}
                                                >
                                                    <Box
                                                        component="span"
                                                        sx={{
                                                            alignItems: 'center',
                                                            backgroundColor: checked ? palette.accent : 'transparent',
                                                            border: `1px solid ${checked ? palette.accent : palette.borderStrong}`,
                                                            color: palette.accentContrast,
                                                            display: 'inline-flex',
                                                            flexShrink: 0,
                                                            height: 16,
                                                            justifyContent: 'center',
                                                            mr: 1,
                                                            width: 16,
                                                        }}
                                                    >
                                                        {checked ? <Check size={12} /> : null}
                                                    </Box>
                                                    <Typography
                                                        noWrap
                                                        sx={{ color: 'inherit', fontSize: 13, fontWeight: 'inherit', minWidth: 0 }}
                                                    >
                                                        {item.title || t('aiAssistant.newChat')}
                                                    </Typography>
                                                </Button>
                                            </Box>
                                        )
                                    }
                                    return (
                                        <Box
                                            className="ai-session-row"
                                            key={item.id}
                                            sx={{
                                                alignItems: 'center',
                                                backgroundColor: selected ? palette.accentSoft : 'transparent',
                                                borderLeft: `2px solid ${selected ? palette.accent : 'transparent'}`,
                                                display: 'flex',
                                                gap: 0.25,
                                                minHeight: 36,
                                                pr: 0.25,
                                                transition: 'background-color 120ms ease',
                                                '&:hover': {
                                                    backgroundColor: selected ? palette.accentSoft : palette.panelHover,
                                                    '& .ai-session-pin': { opacity: 0 },
                                                    '& .ai-session-more': { opacity: 1 },
                                                },
                                                '&:focus-within': {
                                                    '& .ai-session-pin': { opacity: 0 },
                                                    '& .ai-session-more': { opacity: 1 },
                                                },
                                            }}
                                        >
                                            {inlineDeleteTargetId === item.id ? (
                                                <Box
                                                    sx={{
                                                        alignItems: 'center',
                                                        display: 'flex',
                                                        flex: 1,
                                                        gap: 0.5,
                                                        minWidth: 0,
                                                        pl: 1.25,
                                                        pr: 0.25,
                                                    }}
                                                >
                                                    <Typography
                                                        noWrap
                                                        sx={{
                                                            color: palette.text,
                                                            flex: 1,
                                                            fontSize: 13,
                                                            fontWeight: selected ? 600 : 500,
                                                            minWidth: 0,
                                                        }}
                                                    >
                                                        {item.title || t('aiAssistant.newChat')}
                                                    </Typography>
                                                    {renderInlineDeleteActions(item)}
                                                </Box>
                                            ) : (
                                                <>
                                                    <Button
                                                        onClick={() => void loadSession(item.id)}
                                                        sx={{
                                                            borderRadius: 0,
                                                            color: selected ? palette.text : palette.subtleText,
                                                            flex: 1,
                                                            fontSize: 13,
                                                            fontWeight: selected ? 600 : 500,
                                                            justifyContent: 'flex-start',
                                                            lineHeight: 1.4,
                                                            minHeight: 36,
                                                            minWidth: 0,
                                                            px: 1.25,
                                                            py: 0.75,
                                                            textAlign: 'left',
                                                            textTransform: 'none',
                                                            '&:hover': { backgroundColor: 'transparent' },
                                                        }}
                                                        title={item.title || t('aiAssistant.newChat')}
                                                    >
                                                        <Typography noWrap sx={{ color: 'inherit', fontSize: 13, fontWeight: 'inherit', minWidth: 0 }}>
                                                            {item.title || t('aiAssistant.newChat')}
                                                        </Typography>
                                                    </Button>
                                                    {relativeTime ? (
                                                        <Typography
                                                            className="ai-session-time"
                                                            title={absoluteTime}
                                                            sx={{
                                                                color: palette.placeholderText,
                                                                flexShrink: 0,
                                                                fontSize: 11,
                                                                lineHeight: 1.2,
                                                                whiteSpace: 'nowrap',
                                                            }}
                                                        >
                                                            {relativeTime}
                                                        </Typography>
                                                    ) : null}
                                                    <Box
                                                        sx={{
                                                            alignItems: 'center',
                                                            display: 'flex',
                                                            flexShrink: 0,
                                                            height: 24,
                                                            justifyContent: 'center',
                                                            position: 'relative',
                                                            width: 24,
                                                        }}
                                                    >
                                                        {item.pinned ? (
                                                            <Box
                                                                className="ai-session-pin"
                                                                component="span"
                                                                title={t('aiAssistant.pinnedLabel')}
                                                                sx={{
                                                                    alignItems: 'center',
                                                                    color: selected ? palette.accent : palette.subtleText,
                                                                    display: 'inline-flex',
                                                                    opacity: 1,
                                                                    transition: 'opacity 120ms ease',
                                                                }}
                                                            >
                                                                <Pin fill="currentColor" size={11} />
                                                            </Box>
                                                        ) : null}
                                                        <IconButton
                                                            aria-label={t('aiAssistant.moreActions')}
                                                            className="ai-session-more"
                                                            onClick={(event) => {
                                                                event.stopPropagation()
                                                                setSessionActionErrorCode(null)
                                                                setSessionMenu({ anchor: event.currentTarget, session: item })
                                                            }}
                                                            size="small"
                                                            sx={{
                                                                borderRadius: 0,
                                                                color: palette.subtleText,
                                                                flexShrink: 0,
                                                                height: 24,
                                                                opacity: item.pinned ? 0 : selected ? 1 : 0,
                                                                p: 0.25,
                                                                transition: 'opacity 120ms ease',
                                                                width: 24,
                                                                ...(item.pinned ? { inset: 0, position: 'absolute' } : {}),
                                                                '&:hover': { backgroundColor: palette.panelBg, color: palette.text },
                                                            }}
                                                        >
                                                            <EllipsisVertical size={15} />
                                                        </IconButton>
                                                    </Box>
                                                </>
                                            )}
                                        </Box>
                                    )
                                })}
                            </Box>
                        ))}
                    </Box>
                    {!selectionMode ? (
                        <Box
                            sx={{
                                alignItems: 'center',
                                borderTop: `1px solid ${palette.border}`,
                                display: 'flex',
                                flexShrink: 0,
                                gap: 1,
                                justifyContent: 'space-between',
                                px: 1.5,
                                py: 0.75,
                            }}
                        >
                            <Tooltip title={t('aiAssistant.selectConversations')}>
                                <span>
                                    <IconButton
                                        aria-label={t('aiAssistant.selectConversations')}
                                        disabled={sessions.length === 0}
                                        onClick={enterSelectionMode}
                                        size="small"
                                        sx={sidebarIconSx}
                                    >
                                        <ListChecks size={15} />
                                    </IconButton>
                                </span>
                            </Tooltip>
                            <Tooltip title={t('aiAssistant.collapseHistory')}>
                                <span>
                                    <IconButton
                                        aria-label={t('aiAssistant.collapseHistory')}
                                        onClick={toggleHistoryCollapsed}
                                        size="small"
                                        sx={sidebarIconSx}
                                    >
                                        <PanelLeftClose size={15} />
                                    </IconButton>
                                </span>
                            </Tooltip>
                        </Box>
                    ) : (
                        <Box
                            sx={{
                                alignItems: 'center',
                                borderTop: `1px solid ${palette.border}`,
                                display: 'flex',
                                flexShrink: 0,
                                gap: 1,
                                justifyContent: 'space-between',
                                px: 1.5,
                                py: 1.25,
                            }}
                        >
                            <Button
                                onClick={toggleSelectAll}
                                size="small"
                                startIcon={allSessionsSelected ? <Check size={13} /> : <Square size={13} />}
                                sx={{
                                    borderRadius: 0,
                                    color: palette.subtleText,
                                    fontSize: 12.5,
                                    fontWeight: 500,
                                    minWidth: 0,
                                    px: 0.75,
                                    textTransform: 'none',
                                    '&:hover': { backgroundColor: 'transparent', color: palette.text },
                                    '& .MuiButton-startIcon': { marginLeft: 0, marginRight: 0.5 },
                                }}
                            >
                                {allSessionsSelected ? t('aiAssistant.deselectAll') : t('aiAssistant.selectAll')}
                            </Button>
                            <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center' }}>
                                <Button
                                    onClick={exitSelectionMode}
                                    size="small"
                                    sx={{
                                        borderRadius: 0,
                                        color: palette.subtleText,
                                        fontSize: 12.5,
                                        fontWeight: 500,
                                        minWidth: 0,
                                        px: 0.75,
                                        textTransform: 'none',
                                        '&:hover': { backgroundColor: 'transparent', color: palette.text },
                                    }}
                                >
                                    {t('aiAssistant.cancel')}
                                </Button>
                                <Button
                                    disabled={selectedSessionIds.length === 0}
                                    onClick={openBatchDelete}
                                    size="small"
                                    startIcon={<Trash2 size={13} />}
                                    sx={{
                                        borderRadius: 0,
                                        color: palette.danger,
                                        fontSize: 12.5,
                                        fontWeight: 600,
                                        minWidth: 0,
                                        px: 0.75,
                                        textTransform: 'none',
                                        '&:hover': { backgroundColor: palette.dangerSoft },
                                        '&.Mui-disabled': { color: palette.placeholderText },
                                        '& .MuiButton-startIcon': { marginLeft: 0, marginRight: 0.5 },
                                    }}
                                >
                                    {t('aiAssistant.delete')}
                                </Button>
                            </Stack>
                        </Box>
                    )}
                </Box>
            ) : null}
            <Menu
                anchorEl={sessionMenu?.anchor ?? null}
                onClose={() => setSessionMenu(null)}
                open={Boolean(sessionMenu)}
                sx={{ zIndex: 1800 }}
                slotProps={{
                    paper: {
                        sx: {
                            backgroundColor: palette.panelBg,
                            border: `1px solid ${palette.borderStrong}`,
                            borderRadius: 0,
                            boxShadow:
                                colorMode === 'dark'
                                    ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                    : '0 12px 28px rgba(15, 23, 42, 0.12)',
                            color: palette.text,
                            minWidth: 148,
                        },
                    },
                }}
            >
                <MenuItem
                    onClick={() => void handleTogglePin()}
                    sx={{
                        borderRadius: 0,
                        color: palette.text,
                        fontSize: 13,
                        minHeight: 34,
                        '&:hover': { backgroundColor: palette.panelSoft },
                    }}
                >
                    {sessionMenu?.session.pinned ? (
                        <PinOff size={14} style={{ marginRight: 8 }} />
                    ) : (
                        <Pin size={14} style={{ marginRight: 8 }} />
                    )}
                    {t(sessionMenu?.session.pinned ? 'aiAssistant.unpin' : 'aiAssistant.pin')}
                </MenuItem>
                <MenuItem
                    onClick={openRename}
                    sx={{
                        borderRadius: 0,
                        color: palette.text,
                        fontSize: 13,
                        minHeight: 34,
                        '&:hover': { backgroundColor: palette.panelSoft },
                    }}
                >
                    <Pencil size={14} style={{ marginRight: 8 }} />
                    {t('aiAssistant.rename')}
                </MenuItem>
                <Divider sx={{ borderColor: palette.border }} />
                <MenuItem
                    onClick={openDeleteFromMenu}
                    sx={{
                        borderRadius: 0,
                        color: palette.danger,
                        fontSize: 13,
                        minHeight: 34,
                        '&:hover': { backgroundColor: palette.dangerSoft },
                    }}
                >
                    <Trash2 size={14} style={{ marginRight: 8 }} />
                    {t('aiAssistant.delete')}
                </MenuItem>
            </Menu>
            <Box sx={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, minWidth: 0 }}>
                <Box sx={{ backgroundColor: palette.panelBg, borderBottom: `1px solid ${palette.border}`, flexShrink: 0 }}>
                    <Stack
                        direction="row"
                        sx={{
                            alignItems: 'center',
                            height: 46,
                            justifyContent: 'space-between',
                            px: compact ? 2 : 3,
                            py: 0,
                            width: '100%',
                        }}
                    >
                        <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center', flex: 1, minWidth: 0 }}>
                            {compact || (!compact && historyCollapsed) ? (
                                <Box
                                    sx={{
                                        alignItems: 'center',
                                        backgroundColor: palette.accentSoft,
                                        border: `1px solid ${palette.border}`,
                                        borderRadius: 0,
                                        color: palette.accent,
                                        display: 'flex',
                                        flexShrink: 0,
                                        height: 28,
                                        justifyContent: 'center',
                                        width: 28,
                                    }}
                                >
                                    <Sparkles size={15} />
                                </Box>
                            ) : null}
                            {!compact && historyCollapsed ? (
                                <Tooltip title={t('aiAssistant.expandHistory')}>
                                    <span>
                                        <IconButton
                                            aria-label={t('aiAssistant.expandHistory')}
                                            onClick={toggleHistoryCollapsed}
                                            size="small"
                                            sx={{ ...actionButtonSx, display: { xs: 'none', md: 'inline-flex' } }}
                                        >
                                            <PanelLeftOpen size={15} />
                                        </IconButton>
                                    </span>
                                </Tooltip>
                            ) : null}
                            {!compact ? (
                                <Typography
                                    noWrap
                                    sx={{
                                        color: palette.text,
                                        display: { xs: 'none', md: 'block' },
                                        fontSize: 14,
                                        fontWeight: 600,
                                        lineHeight: 1.3,
                                        minWidth: 0,
                                        overflow: 'hidden',
                                        textOverflow: 'ellipsis',
                                    }}
                                >
                                    {activeSessionTitle || t('aiAssistant.newChat')}
                                </Typography>
                            ) : null}
                            <Button
                                aria-label={t('aiAssistant.history')}
                                disabled={!available}
                                endIcon={<ChevronDown size={14} />}
                                onClick={openHistory}
                                sx={{
                                    borderRadius: 0,
                                    color: palette.text,
                                    display: compact ? 'inline-flex' : { xs: 'inline-flex', md: 'none' },
                                    fontSize: 14,
                                    fontWeight: 600,
                                    gap: 0.25,
                                    justifyContent: 'flex-start',
                                    lineHeight: 1.3,
                                    maxWidth: '100%',
                                    minHeight: 30,
                                    minWidth: 0,
                                    px: 0.75,
                                    py: 0.5,
                                    textTransform: 'none',
                                    '&:hover': { backgroundColor: palette.panelSoft },
                                    '&.Mui-disabled': { color: palette.placeholderText },
                                    '& .MuiButton-endIcon': { flexShrink: 0, marginLeft: 0.5, marginRight: 0 },
                                }}
                            >
                                <Typography
                                    component="span"
                                    noWrap
                                    sx={{ fontSize: 'inherit', fontWeight: 'inherit', minWidth: 0 }}
                                >
                                    {activeSessionTitle || t('aiAssistant.newChat')}
                                </Typography>
                            </Button>
                        </Stack>
                        <Stack direction="row" spacing={compact ? 0.25 : 0.75} sx={{ alignItems: 'center', flexShrink: 0 }}>
                            <Stack
                                direction="row"
                                spacing={compact ? 0.25 : 0.75}
                                sx={{
                                    alignItems: 'center',
                                    display: compact || historyCollapsed ? 'flex' : { xs: 'flex', md: 'none' },
                                }}
                            >
                                <Tooltip title={t('aiAssistant.newChat')}>
                                    <span>
                                        <IconButton
                                            aria-label={t('aiAssistant.newChat')}
                                            disabled={!canSend && messages.length === 0}
                                            onClick={newChat}
                                            size="small"
                                            sx={compact || onClose ? compactHeaderIconSx : actionButtonSx}
                                        >
                                            <Plus size={15} />
                                        </IconButton>
                                    </span>
                                </Tooltip>
                            </Stack>
                            {onToggleFullscreen ? (
                                <Tooltip title={fullscreen ? t('aiAssistant.exitFullscreen') : t('aiAssistant.fullscreen')}>
                                    <span>
                                        <IconButton
                                            aria-label={fullscreen ? t('aiAssistant.exitFullscreen') : t('aiAssistant.fullscreen')}
                                            onClick={onToggleFullscreen}
                                            size="small"
                                            sx={compactHeaderIconSx}
                                        >
                                            {fullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
                                        </IconButton>
                                    </span>
                                </Tooltip>
                            ) : null}
                            {onClose ? (
                                <Tooltip title={t('aiAssistant.close')}>
                                    <span>
                                        <IconButton
                                            aria-label={t('aiAssistant.close')}
                                            onClick={onClose}
                                            size="small"
                                            sx={compactHeaderIconSx}
                                        >
                                            <X size={16} />
                                        </IconButton>
                                    </span>
                                </Tooltip>
                            ) : null}
                        </Stack>
                    </Stack>
                    <Popover
                        anchorEl={historyAnchor}
                        anchorOrigin={{ horizontal: 'left', vertical: 'bottom' }}
                        marginThreshold={8}
                        onClose={closeHistory}
                        open={Boolean(historyAnchor)}
                        sx={{ zIndex: 1800 }}
                        slotProps={{
                            paper: {
                                sx: {
                                    backgroundColor: palette.panelBg,
                                    border: `1px solid ${palette.borderStrong}`,
                                    borderRadius: 0,
                                    boxShadow:
                                        colorMode === 'dark'
                                            ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                            : '0 12px 28px rgba(15, 23, 42, 0.12)',
                                    color: palette.text,
                                    display: 'flex',
                                    flexDirection: 'column',
                                    maxHeight: 440,
                                    maxWidth: 'calc(100vw - 24px)',
                                    mt: 0.75,
                                    overflow: 'hidden',
                                    width: 336,
                                },
                            },
                        }}
                        transformOrigin={{ horizontal: 'left', vertical: 'top' }}
                    >
                        <Box sx={{ borderBottom: `1px solid ${palette.border}`, p: 1.25 }}>
                            <TextField
                                autoFocus
                                fullWidth
                                onChange={(event) => setHistoryQuery(event.target.value)}
                                placeholder={t('aiAssistant.search')}
                                size="small"
                                slotProps={{
                                    input: {
                                        startAdornment: (
                                            <InputAdornment position="start">
                                                <Search size={14} style={{ color: palette.subtleText }} />
                                            </InputAdornment>
                                        ),
                                    },
                                }}
                                sx={{
                                    ...getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 34 }),
                                    '& .MuiInputBase-input': { fontSize: 13 },
                                }}
                                value={historyQuery}
                            />
                        </Box>
                        <Box
                            sx={{
                                flex: 1,
                                minHeight: 0,
                                overflowY: 'auto',
                                px: 0.75,
                                py: 0.75,
                                ...thinScrollbarSx,
                            }}
                        >
                            {sessionActionErrorCode ? (
                                <Typography sx={{ color: palette.danger, fontSize: 12, px: 1.25, py: 0.75 }}>
                                    {t(aiErrorMessageKey(sessionActionErrorCode), {
                                        defaultValue: t('aiAssistant.errors.generic'),
                                    })}
                                </Typography>
                            ) : null}
                            {sessionsLoading ? (
                                <Stack
                                    direction="row"
                                    spacing={1}
                                    sx={{
                                        alignItems: 'center',
                                        color: palette.subtleText,
                                        fontSize: 12.5,
                                        px: 1.25,
                                        py: 1.25,
                                    }}
                                >
                                    <CircularProgress size={13} />
                                    <Typography component="span" sx={{ fontSize: 'inherit' }}>
                                        {t('aiAssistant.loadingHistory')}
                                    </Typography>
                                </Stack>
                            ) : null}
                            {!sessionsLoading && sessions.length === 0 ? (
                                <Typography sx={{ color: palette.subtleText, fontSize: 12.5, px: 1.25, py: 1.25 }}>
                                    {t('aiAssistant.noHistory')}
                                </Typography>
                            ) : null}
                            {!sessionsLoading && sessions.length > 0 && historyDropdownGroups.length === 0 ? (
                                <Typography sx={{ color: palette.subtleText, fontSize: 12.5, px: 1.25, py: 1.25 }}>
                                    {t('aiAssistant.historyNoMatches')}
                                </Typography>
                            ) : null}
                            {!sessionsLoading
                                ? historyDropdownGroups.map((group) => (
                                    <Box key={group.key} sx={{ '& + &': { mt: 0.75 } }}>
                                        <Typography
                                            sx={{
                                                color: palette.subtleText,
                                                fontSize: 11,
                                                fontWeight: 700,
                                                letterSpacing: '0.06em',
                                                pb: 0.5,
                                                pt: 0.75,
                                                px: 1.25,
                                                textTransform: 'uppercase',
                                            }}
                                        >
                                            {t(sessionHistoryGroupLabelKey(group.key))}
                                        </Typography>
                                        {group.sessions.map((item) => {
                                            const selected = item.id === sessionId
                                            const relativeTime = formatRelativeSessionTime(
                                                item,
                                                i18n.language,
                                                t('aiAssistant.historyJustNow'),
                                            )
                                            const absoluteTime = formatSessionAbsoluteTime(item, i18n.language)
                                            const confirming = inlineDeleteTargetId === item.id
                                            return (
                                                <Box
                                                    className="ai-history-row"
                                                    key={item.id}
                                                    sx={{
                                                        alignItems: 'center',
                                                        backgroundColor: selected
                                                            ? palette.accentSoft
                                                            : 'transparent',
                                                        display: 'flex',
                                                        minHeight: 34,
                                                        position: 'relative',
                                                        transition: 'background-color 120ms ease',
                                                        '&:hover': {
                                                            backgroundColor: selected
                                                                ? palette.accentSoft
                                                                : palette.panelSoft,
                                                        },
                                                        '&:focus-within': {
                                                            backgroundColor: selected
                                                                ? palette.accentSoft
                                                                : palette.panelSoft,
                                                        },
                                                        '&:hover .ai-history-time, &:focus-within .ai-history-time': {
                                                            opacity: 0,
                                                        },
                                                        '&:hover .ai-history-delete, &:focus-within .ai-history-delete': {
                                                            opacity: 1,
                                                            pointerEvents: 'auto',
                                                        },
                                                    }}
                                                >
                                                    {confirming ? (
                                                        <Box
                                                            sx={{
                                                                alignItems: 'center',
                                                                display: 'flex',
                                                                flex: 1,
                                                                gap: 0.5,
                                                                minWidth: 0,
                                                                pl: 1.25,
                                                                pr: 0.5,
                                                                py: 0.75,
                                                            }}
                                                        >
                                                            <Typography
                                                                noWrap
                                                                sx={{
                                                                    color: palette.text,
                                                                    flex: 1,
                                                                    fontSize: 13,
                                                                    fontWeight: selected ? 600 : 500,
                                                                    minWidth: 0,
                                                                }}
                                                            >
                                                                {item.title || t('aiAssistant.newChat')}
                                                            </Typography>
                                                            {renderInlineDeleteActions(item)}
                                                        </Box>
                                                    ) : (
                                                        <>
                                                            <Button
                                                                onClick={() => {
                                                                    void loadSession(item.id)
                                                                    closeHistory()
                                                                }}
                                                                sx={{
                                                                    borderRadius: 0,
                                                                    color: palette.text,
                                                                    flex: 1,
                                                                    fontSize: 13,
                                                                    fontWeight: selected ? 600 : 500,
                                                                    justifyContent: 'space-between',
                                                                    minHeight: 34,
                                                                    minWidth: 0,
                                                                    pl: 1.25,
                                                                    pr: 0.75,
                                                                    py: 0.75,
                                                                    textAlign: 'left',
                                                                    textTransform: 'none',
                                                                    width: '100%',
                                                                    '&:hover': { backgroundColor: 'transparent' },
                                                                }}
                                                            >
                                                                <Typography
                                                                    noWrap
                                                                    sx={{
                                                                        color: 'inherit',
                                                                        flex: 1,
                                                                        fontSize: 13,
                                                                        fontWeight: 'inherit',
                                                                        minWidth: 0,
                                                                        textAlign: 'left',
                                                                    }}
                                                                >
                                                                    {item.title || t('aiAssistant.newChat')}
                                                                </Typography>
                                                                {relativeTime ? (
                                                                    <Typography
                                                                        className="ai-history-time"
                                                                        component="span"
                                                                        title={absoluteTime}
                                                                        sx={{
                                                                            color: palette.placeholderText,
                                                                            flexShrink: 0,
                                                                            fontSize: 11,
                                                                            lineHeight: 1.2,
                                                                            ml: 1,
                                                                            transition: 'opacity 120ms ease',
                                                                            whiteSpace: 'nowrap',
                                                                        }}
                                                                    >
                                                                        {relativeTime}
                                                                    </Typography>
                                                                ) : null}
                                                            </Button>
                                                            <Tooltip title={t('aiAssistant.delete')}>
                                                                <IconButton
                                                                    aria-label={t('aiAssistant.delete')}
                                                                    className="ai-history-delete"
                                                                    onClick={(event) => {
                                                                        event.stopPropagation()
                                                                        setSessionActionErrorCode(null)
                                                                        setInlineDeleteTargetId(item.id)
                                                                    }}
                                                                    size="small"
                                                                    sx={{
                                                                        borderRadius: 0,
                                                                        color: palette.subtleText,
                                                                        height: 24,
                                                                        opacity: 0,
                                                                        p: 0.25,
                                                                        pointerEvents: 'none',
                                                                        position: 'absolute',
                                                                        right: 6,
                                                                        top: '50%',
                                                                        transform: 'translateY(-50%)',
                                                                        transition: 'opacity 120ms ease',
                                                                        width: 24,
                                                                        '&:hover': {
                                                                            backgroundColor: palette.panelHover,
                                                                            color: palette.danger,
                                                                        },
                                                                    }}
                                                                >
                                                                    <Trash2 size={14} />
                                                                </IconButton>
                                                            </Tooltip>
                                                        </>
                                                    )}
                                                </Box>
                                            )
                                        })}
                                    </Box>
                                ))
                                : null}
                        </Box>
                        <Box sx={{ borderTop: `1px solid ${palette.border}`, p: 1 }}>
                            <Button
                                fullWidth
                                onClick={() => {
                                    if (selectionMode) {
                                        exitSelectionMode()
                                    }
                                    newChat()
                                    closeHistory()
                                }}
                                startIcon={<Plus size={14} />}
                                variant="outlined"
                                sx={{
                                    alignItems: 'center',
                                    backgroundColor: palette.panelBg,
                                    borderColor: palette.border,
                                    borderRadius: 0,
                                    boxShadow: 'none',
                                    color: palette.text,
                                    fontSize: 13,
                                    fontWeight: 600,
                                    height: 34,
                                    justifyContent: 'center',
                                    textTransform: 'none',
                                    '&:hover': {
                                        backgroundColor: palette.panelHover,
                                        borderColor: palette.borderStrong,
                                        boxShadow: 'none',
                                    },
                                }}
                            >
                                {t('aiAssistant.newChat')}
                            </Button>
                        </Box>
                    </Popover>
                </Box>

                <Box
                    ref={messagesScrollRef}
                    sx={{ flex: 1, minHeight: 0, overflowY: 'auto', px: compact ? 2 : 3, py: compact ? 2 : 3, ...thinScrollbarSx }}
                >
                    <Box
                        sx={{
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 2.25,
                            minHeight: messages.length === 0 ? '100%' : undefined,
                            mx: 'auto',
                            maxWidth: compact ? 'none' : 900,
                            width: '100%',
                        }}
                    >
                        {statusLoading || loadingSession ? (
                            <Box sx={{ alignItems: 'center', display: 'flex', flex: 1, justifyContent: 'center' }}>
                                <CircularProgress size={24} />
                            </Box>
                        ) : null}
                        {!statusLoading && !loadingSession && messages.length === 0 ? (
                            <Box
                                sx={{
                                    alignItems: 'center',
                                    display: 'flex',
                                    flex: 1,
                                    flexDirection: 'column',
                                    gap: 1.5,
                                    justifyContent: 'center',
                                    py: compact ? 2 : 4,
                                    textAlign: 'center',
                                }}
                            >
                                <Stack direction="row" spacing={1.25} sx={{ alignItems: 'center', justifyContent: 'center' }}>
                                    <Box
                                        sx={{
                                            alignItems: 'center',
                                            backgroundColor: palette.accentSoft,
                                            border: `1px solid ${palette.border}`,
                                            borderRadius: 0,
                                            color: palette.accent,
                                            display: 'flex',
                                            height: 40,
                                            justifyContent: 'center',
                                            width: 40,
                                        }}
                                    >
                                        <Sparkles size={19} />
                                    </Box>
                                    <Typography sx={{ color: palette.text, fontSize: compact ? 18 : 20, fontWeight: 600, lineHeight: 1.3 }}>
                                        {t('aiAssistant.emptyTitle')}
                                    </Typography>
                                </Stack>
                                <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.7, maxWidth: 520 }}>
                                    {t('aiAssistant.empty')}
                                </Typography>
                                {ready ? (
                                    <Box sx={{ maxWidth: compact ? '100%' : 760, mt: 1, width: '100%' }}>
                                        <Typography sx={{ color: palette.subtleText, fontSize: 12, fontWeight: 600, mb: 1 }}>
                                            {t('aiAssistant.suggestions.title')}
                                        </Typography>
                                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center' }}>
                                            {suggestionKeys.map((key) => (
                                                <Button
                                                    key={key}
                                                    disabled={!canSend}
                                                    onClick={() => void sendMessage(t(key), [], selectedModelRef)}
                                                    variant="outlined"
                                                    sx={{
                                                        backgroundColor: palette.panelSoft,
                                                        borderColor: palette.border,
                                                        borderRadius: 0,
                                                        boxShadow: 'none',
                                                        color: palette.text,
                                                        fontSize: 13,
                                                        fontWeight: 500,
                                                        lineHeight: 1.45,
                                                        minHeight: 34,
                                                        px: 1.5,
                                                        py: 0.75,
                                                        textTransform: 'none',
                                                        '&:hover': {
                                                            backgroundColor: palette.panelHover,
                                                            borderColor: palette.accent,
                                                            boxShadow: 'none',
                                                        },
                                                        '&.Mui-disabled': {
                                                            borderColor: palette.border,
                                                            color: palette.placeholderText,
                                                        },
                                                    }}
                                                >
                                                    {t(key)}
                                                </Button>
                                            ))}
                                        </Box>
                                    </Box>
                                ) : null}
                            </Box>
                        ) : null}
                        {messages.map((message, index) => {
                            const isUser = message.role === 'user'
                            const isEmptyStreaming =
                                !isUser && message.streaming && !message.text && !message.error_code
                            if (isUser) {
                                return (
                                    <Box
                                        key={`${message.role}-${index}`}
                                        sx={{
                                            alignSelf: 'flex-end',
                                            backgroundColor: palette.accentSoft,
                                            border: `1px solid ${palette.border}`,
                                            borderRadius: '10px',
                                            color: palette.text,
                                            maxWidth: { xs: '88%', sm: '72%' },
                                            px: 1.75,
                                            py: 1.25,
                                            whiteSpace: 'pre-wrap',
                                            wordBreak: 'break-word',
                                        }}
                                    >
                                        {message.attachments?.length ? (
                                            <Stack
                                                direction="row"
                                                sx={{ flexWrap: 'wrap', gap: 0.75, mb: message.text ? 0.75 : 0 }}
                                            >
                                                {message.attachments.map((attachment, attachmentIndex) => {
                                                    const isImage =
                                                        Boolean(attachment.previewUrl) &&
                                                        Boolean(attachment.mime?.toLowerCase().startsWith('image/'))
                                                    return (
                                                        <Box
                                                            key={`${attachment.name}-${attachmentIndex}`}
                                                            sx={{
                                                                alignItems: 'center',
                                                                backgroundColor: palette.panelBg,
                                                                border: `1px solid ${palette.border}`,
                                                                display: 'flex',
                                                                gap: 0.5,
                                                                maxWidth: 220,
                                                                minWidth: 0,
                                                                p: 0.5,
                                                            }}
                                                        >
                                                            {isImage ? (
                                                                <Box
                                                                    alt={attachment.name}
                                                                    component="img"
                                                                    src={attachment.previewUrl}
                                                                    sx={{
                                                                        flexShrink: 0,
                                                                        height: 36,
                                                                        objectFit: 'cover',
                                                                        width: 36,
                                                                    }}
                                                                />
                                                            ) : (
                                                                <FileText
                                                                    size={14}
                                                                    style={{ color: palette.subtleText, flexShrink: 0 }}
                                                                />
                                                            )}
                                                            <Typography
                                                                noWrap
                                                                sx={{ color: palette.text, fontSize: 12, minWidth: 0 }}
                                                            >
                                                                {attachment.name}
                                                            </Typography>
                                                        </Box>
                                                    )
                                                })}
                                            </Stack>
                                        ) : null}
                                        <Typography sx={{ color: 'inherit', fontSize: 14.5, lineHeight: 1.72 }}>
                                            {message.text}
                                        </Typography>
                                    </Box>
                                )
                            }
                            return (
                                <Box
                                    key={`${message.role}-${index}`}
                                    sx={{
                                        alignItems: 'flex-start',
                                        display: 'flex',
                                        gap: 1.25,
                                        maxWidth: '100%',
                                    }}
                                >
                                    <Box
                                        sx={{
                                            alignItems: 'center',
                                            backgroundColor: palette.accentSoft,
                                            border: 'none',
                                            borderRadius: '8px',
                                            color: palette.accent,
                                            display: 'flex',
                                            flexShrink: 0,
                                            height: 26,
                                            justifyContent: 'center',
                                            mt: 0.15,
                                            width: 26,
                                        }}
                                    >
                                        <Sparkles size={14} />
                                    </Box>
                                    <Box sx={{ flex: 1, minWidth: 0, maxWidth: 'calc(100% - 40px)' }}>
                                        {isEmptyStreaming ? (
                                            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', py: 0.5 }}>
                                                <CircularProgress size={12} sx={{ color: palette.accent }} />
                                                <Typography sx={{ color: palette.subtleText, fontSize: 14, lineHeight: 1.7 }}>
                                                    {t(
                                                        waitingForPermission
                                                            ? 'aiAssistant.permissions.waiting'
                                                            : 'aiAssistant.thinking',
                                                    )}
                                                </Typography>
                                            </Stack>
                                        ) : null}
                                        {!isEmptyStreaming && message.text ? (
                                            <AiMarkdown palette={palette} text={message.text} />
                                        ) : null}
                                        {message.error_code ? (
                                            <Box
                                                sx={{
                                                    alignItems: 'flex-start',
                                                    color: palette.danger,
                                                    display: 'flex',
                                                    gap: 1,
                                                    mt: message.text ? 1 : 0.25,
                                                }}
                                            >
                                                <CircleAlert size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                                                <Typography sx={{ color: 'inherit', fontSize: 13, lineHeight: 1.6 }}>
                                                    {t(aiErrorMessageKey(message.error_code), {
                                                        defaultValue: t('aiAssistant.errors.generic'),
                                                    })}
                                                </Typography>
                                            </Box>
                                        ) : null}
                                        {!message.streaming && (message.text || message.error_code) ? (
                                            <Stack direction="row" spacing={0.25} sx={{ alignItems: 'center', ml: -0.5, mt: 0.5 }}>
                                                {message.text ? (
                                                    <Tooltip
                                                        placement="top"
                                                        slotProps={chatTooltipSlotProps}
                                                        title={
                                                            copiedIndex === index
                                                                ? t('aiAssistant.copied')
                                                                : t('aiAssistant.copy')
                                                        }
                                                    >
                                                        <span>
                                                            <IconButton
                                                                aria-label={t('aiAssistant.copy')}
                                                                onClick={() => void handleCopyMessage(message.text, index)}
                                                                size="small"
                                                                sx={messageActionSx}
                                                            >
                                                                {copiedIndex === index ? (
                                                                    <Check size={14} />
                                                                ) : (
                                                                    <Copy size={14} />
                                                                )}
                                                            </IconButton>
                                                        </span>
                                                    </Tooltip>
                                                ) : null}
                                                {index === lastAssistantIndex && canRegenerate ? (
                                                    <Tooltip
                                                        placement="top"
                                                        slotProps={chatTooltipSlotProps}
                                                        title={t('aiAssistant.regenerate')}
                                                    >
                                                        <span>
                                                            <IconButton
                                                                aria-label={t('aiAssistant.regenerate')}
                                                                onClick={() => void regenerate(selectedModelRef)}
                                                                size="small"
                                                                sx={messageActionSx}
                                                            >
                                                                <RotateCcw size={14} />
                                                            </IconButton>
                                                        </span>
                                                    </Tooltip>
                                                ) : null}
                                            </Stack>
                                        ) : null}
                                    </Box>
                                </Box>
                            )
                        })}
                        {errorCode ? (
                            <Alert severity="error" variant="outlined" sx={noticeSx}>
                                {t(aiErrorMessageKey(errorCode), {
                                    defaultValue: t('aiAssistant.errors.generic'),
                                })}
                            </Alert>
                        ) : null}
                    </Box>
                </Box>

                {statusNotice ? (
                    <Box
                        sx={{
                            flexShrink: 0,
                            mx: 'auto',
                            maxWidth: compact ? 'none' : 900,
                            pb: 1,
                            px: compact ? 2 : 3,
                            width: '100%',
                        }}
                    >
                        {statusNotice}
                    </Box>
                ) : null}

                <Box sx={{ backgroundColor: palette.panelBg, flexShrink: 0, px: compact ? 2 : 3, pb: compact ? 1.5 : 2, pt: 0.5 }}>
                    <Box sx={{ mx: 'auto', maxWidth: compact ? 'none' : 900, width: '100%' }}>
                        {activePermission ? (
                            <AiPermissionCard
                                key={activePermission.id}
                                onReply={replyPermission}
                                palette={palette}
                                permission={activePermission}
                                queueIndex={1}
                                queueTotal={permissions.length}
                            />
                        ) : (
                            <>
                                <Box
                                    onDragLeave={() => setDragActive(false)}
                                    onDragOver={handleComposerDragOver}
                                    onDrop={handleComposerDrop}
                                    sx={{
                                        backgroundColor: dragActive ? palette.accentSoft : palette.panelBg,
                                        border: `1px solid ${dragActive ? palette.accent : palette.borderStrong}`,
                                        borderRadius: '10px',
                                        boxShadow:
                                            colorMode === 'dark'
                                                ? 'none'
                                                : '0 6px 20px rgba(15, 23, 42, 0.06)',
                                        '&:hover': { borderColor: dragActive ? palette.accent : palette.subtleText },
                                        '&:focus-within': {
                                            borderColor: palette.accent,
                                            boxShadow: `0 0 0 3px ${palette.accentSoft}`,
                                        },
                                    }}
                                >
                                    <input
                                        accept={ATTACHMENT_ACCEPT}
                                        multiple
                                        onChange={handleFileInputChange}
                                        ref={fileInputRef}
                                        style={{ display: 'none' }}
                                        type="file"
                                    />
                                    {attachments.length ? (
                                        <Stack
                                            direction="row"
                                            sx={{
                                                flexWrap: 'wrap',
                                                gap: 0.75,
                                                px: compact ? 1 : 1.25,
                                                pt: compact ? 1 : 1.25,
                                            }}
                                        >
                                            {attachments.map((attachment) => (
                                                <Box
                                                    key={attachment.id}
                                                    sx={{
                                                        alignItems: 'center',
                                                        backgroundColor: palette.panelSoft,
                                                        border: `1px solid ${palette.border}`,
                                                        display: 'flex',
                                                        gap: 0.75,
                                                        maxWidth: 240,
                                                        minWidth: 0,
                                                        px: 0.75,
                                                        py: 0.5,
                                                    }}
                                                >
                                                    {attachment.mime.startsWith('image/') ? (
                                                        <Box
                                                            alt={attachment.name}
                                                            component="img"
                                                            src={attachment.uri}
                                                            sx={{
                                                                border: `1px solid ${palette.border}`,
                                                                flexShrink: 0,
                                                                height: 28,
                                                                objectFit: 'cover',
                                                                width: 28,
                                                            }}
                                                        />
                                                    ) : (
                                                        <FileText
                                                            size={16}
                                                            style={{ color: palette.subtleText, flexShrink: 0 }}
                                                        />
                                                    )}
                                                    <Typography
                                                        noWrap
                                                        sx={{ color: palette.text, flex: 1, fontSize: 12.5, minWidth: 0 }}
                                                    >
                                                        {attachment.name}
                                                    </Typography>
                                                    <IconButton
                                                        aria-label={t('aiAssistant.removeAttachment')}
                                                        onClick={() => removeAttachment(attachment.id)}
                                                        size="small"
                                                        sx={{
                                                            borderRadius: 0,
                                                            color: palette.subtleText,
                                                            height: 20,
                                                            p: 0,
                                                            width: 20,
                                                            '&:hover': {
                                                                backgroundColor: 'transparent',
                                                                color: palette.text,
                                                            },
                                                        }}
                                                    >
                                                        <X size={13} />
                                                    </IconButton>
                                                </Box>
                                            ))}
                                        </Stack>
                                    ) : null}
                                    <TextField
                                        disabled={!ready || loadingSession}
                                        fullWidth
                                        maxRows={8}
                                        minRows={2}
                                        multiline
                                        onChange={(event) => setInput(event.target.value)}
                                        onKeyDown={handleKeyDown}
                                        onPaste={(event) => {
                                            const files = Array.from(event.clipboardData?.files || [])
                                            if (files.length > 0) {
                                                event.preventDefault()
                                                void handleFilesAdded(files)
                                            }
                                        }}
                                        placeholder={t('aiAssistant.placeholder')}
                                        sx={composerInputSx}
                                        value={input}
                                        variant="standard"
                                    />
                                    <Stack
                                        direction="row"
                                        spacing={1}
                                        sx={{
                                            alignItems: 'center',
                                            justifyContent: 'space-between',
                                            pb: compact ? 1 : 1.25,
                                            pt: 0.25,
                                            px: compact ? 1 : 1.25,
                                        }}
                                    >
                                        <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center', minWidth: 0 }}>
                                            <Tooltip
                                                placement="top"
                                                slotProps={chatTooltipSlotProps}
                                                title={t('aiAssistant.attach')}
                                            >
                                                <span>
                                                    <IconButton
                                                        aria-label={t('aiAssistant.attach')}
                                                        disabled={!canSend}
                                                        onClick={() => fileInputRef.current?.click()}
                                                        size="small"
                                                        sx={{
                                                            backgroundColor: 'transparent',
                                                            border: 'none',
                                                            borderRadius: 0,
                                                            color: palette.subtleText,
                                                            height: 32,
                                                            width: 32,
                                                            '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                                                            '&.Mui-disabled': { color: palette.placeholderText },
                                                        }}
                                                    >
                                                        <Plus size={18} />
                                                    </IconButton>
                                                </span>
                                            </Tooltip>
                                            <Tooltip
                                                placement="top"
                                                slotProps={chatTooltipSlotProps}
                                                title={t('aiAssistant.permissions.modeTooltip')}
                                            >
                                                <span>
                                                    <Button
                                                        aria-expanded={Boolean(permissionMenuAnchor)}
                                                        aria-haspopup="listbox"
                                                        aria-label={t('aiAssistant.permissions.modeLabel')}
                                                        disabled={!ready || isStreaming || loadingSession || permissionModeBusy}
                                                        onClick={(event) => setPermissionMenuAnchor(event.currentTarget)}
                                                        size="small"
                                                        sx={permissionModeTriggerSx}
                                                    >
                                                        {permissionMode === 'auto' ? <Zap size={14} /> : <ShieldCheck size={14} />}
                                                        <Box
                                                            component="span"
                                                            sx={{
                                                                minWidth: 0,
                                                                overflow: 'hidden',
                                                                textOverflow: 'ellipsis',
                                                                whiteSpace: 'nowrap',
                                                            }}
                                                        >
                                                            {permissionModeLabel}
                                                        </Box>
                                                        {permissionModeBusy ? (
                                                            <CircularProgress size={11} sx={{ color: 'inherit' }} />
                                                        ) : (
                                                            <ChevronDown size={14} style={{ flexShrink: 0, opacity: 0.6 }} />
                                                        )}
                                                    </Button>
                                                </span>
                                            </Tooltip>
                                            <Menu
                                                anchorEl={permissionMenuAnchor}
                                                anchorOrigin={{ horizontal: 'left', vertical: 'top' }}
                                                onClose={() => setPermissionMenuAnchor(null)}
                                                open={Boolean(permissionMenuAnchor)}
                                                slotProps={{
                                                    paper: {
                                                        sx: {
                                                            backgroundColor: palette.panelBg,
                                                            border: `1px solid ${palette.borderStrong}`,
                                                            borderRadius: 0,
                                                            boxShadow:
                                                                colorMode === 'dark'
                                                                    ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                                                    : '0 12px 28px rgba(15, 23, 42, 0.12)',
                                                            color: palette.text,
                                                            maxWidth: 320,
                                                            minWidth: 280,
                                                        },
                                                    },
                                                }}
                                                sx={{ zIndex: 1800 }}
                                                transformOrigin={{ horizontal: 'left', vertical: 'bottom' }}
                                            >
                                                <MenuItem
                                                    onClick={() => void handlePermissionModeChange('ask')}
                                                    selected={permissionMode === 'ask'}
                                                    sx={{
                                                        alignItems: 'flex-start',
                                                        borderRadius: 0,
                                                        color: palette.text,
                                                        display: 'flex',
                                                        gap: 1,
                                                        py: 1,
                                                        whiteSpace: 'normal',
                                                        '&:hover': { backgroundColor: palette.panelSoft },
                                                        '&.Mui-selected': {
                                                            backgroundColor: palette.accentSoft,
                                                            '&:hover': { backgroundColor: palette.accentSoft },
                                                        },
                                                    }}
                                                >
                                                    <ShieldCheck size={15} style={{ flexShrink: 0, marginTop: 2 }} />
                                                    <Box sx={{ flex: 1, minWidth: 0 }}>
                                                        <Typography sx={{ fontSize: 13, fontWeight: 600, lineHeight: 1.4 }}>
                                                            {t('aiAssistant.permissions.modeAskLabel')}
                                                        </Typography>
                                                        <Typography sx={{ color: palette.subtleText, fontSize: 11.5, lineHeight: 1.45, mt: 0.25, whiteSpace: 'normal' }}>
                                                            {t('aiAssistant.permissions.modeAskDesc')}
                                                        </Typography>
                                                    </Box>
                                                    {permissionMode === 'ask' ? <Check size={14} style={{ flexShrink: 0, marginTop: 3 }} /> : null}
                                                </MenuItem>
                                                <MenuItem
                                                    onClick={() => void handlePermissionModeChange('auto')}
                                                    selected={permissionMode === 'auto'}
                                                    sx={{
                                                        alignItems: 'flex-start',
                                                        borderRadius: 0,
                                                        color: palette.text,
                                                        display: 'flex',
                                                        gap: 1,
                                                        py: 1,
                                                        whiteSpace: 'normal',
                                                        '&:hover': { backgroundColor: palette.panelSoft },
                                                        '&.Mui-selected': {
                                                            backgroundColor: palette.accentSoft,
                                                            '&:hover': { backgroundColor: palette.accentSoft },
                                                        },
                                                    }}
                                                >
                                                    <Zap size={15} style={{ flexShrink: 0, marginTop: 2 }} />
                                                    <Box sx={{ flex: 1, minWidth: 0 }}>
                                                        <Typography sx={{ fontSize: 13, fontWeight: 600, lineHeight: 1.4 }}>
                                                            {t('aiAssistant.permissions.modeAutoLabel')}
                                                        </Typography>
                                                        <Typography sx={{ color: palette.subtleText, fontSize: 11.5, lineHeight: 1.45, mt: 0.25, whiteSpace: 'normal' }}>
                                                            {t('aiAssistant.permissions.modeAutoDesc')}
                                                        </Typography>
                                                    </Box>
                                                    {permissionMode === 'auto' ? <Check size={14} style={{ flexShrink: 0, marginTop: 3 }} /> : null}
                                                </MenuItem>
                                            </Menu>
                                            {showModelSelector ? (
                                                <>
                                                    <Tooltip
                                                        placement="top"
                                                        slotProps={chatTooltipSlotProps}
                                                        title={t('aiAssistant.settings.selectModel')}
                                                    >
                                                        <span>
                                                            <Button
                                                                aria-expanded={Boolean(modelMenuAnchor)}
                                                                aria-haspopup="listbox"
                                                                aria-label={t('aiAssistant.settings.model')}
                                                                disabled={!ready || isStreaming || modelsQuery.isFetching}
                                                                onClick={(event) => {
                                                                    setModelMenuWidth(
                                                                        Math.max(
                                                                            Math.round(event.currentTarget.getBoundingClientRect().width),
                                                                            compact ? 240 : 320,
                                                                        ),
                                                                    )
                                                                    setModelMenuAnchor(event.currentTarget)
                                                                }}
                                                                size="small"
                                                                sx={modelTriggerSx}
                                                            >
                                                                <Box
                                                                    component="span"
                                                                    sx={{
                                                                        alignItems: 'center',
                                                                        display: 'flex',
                                                                        gap: 0.5,
                                                                        minWidth: 0,
                                                                        overflow: 'hidden',
                                                                        textOverflow: 'ellipsis',
                                                                        whiteSpace: 'nowrap',
                                                                    }}
                                                                >
                                                                    {selectedModelLabel}
                                                                </Box>
                                                                <ChevronDown size={14} style={{ flexShrink: 0, marginLeft: 2, opacity: 0.6 }} />
                                                            </Button>
                                                        </span>
                                                    </Tooltip>
                                                    <Menu
                                                        anchorEl={modelMenuAnchor}
                                                        anchorOrigin={{ horizontal: 'left', vertical: 'top' }}
                                                        onClose={() => {
                                                            setModelMenuAnchor(null)
                                                            setModelMenuQuery('')
                                                        }}
                                                        open={Boolean(modelMenuAnchor)}
                                                        sx={{ zIndex: 1800 }}
                                                        slotProps={{
                                                            list: {
                                                                sx: {
                                                                    display: 'flex',
                                                                    flex: 1,
                                                                    flexDirection: 'column',
                                                                    minHeight: 0,
                                                                    overflow: 'hidden',
                                                                    p: 0,
                                                                },
                                                            },
                                                            paper: {
                                                                sx: {
                                                                    backgroundColor: palette.panelBg,
                                                                    border: `1px solid ${palette.borderStrong}`,
                                                                    borderRadius: 0,
                                                                    boxShadow:
                                                                        colorMode === 'dark'
                                                                            ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                                                            : '0 12px 28px rgba(15, 23, 42, 0.12)',
                                                                    color: palette.text,
                                                                    display: 'flex',
                                                                    flexDirection: 'column',
                                                                    maxHeight: 'min(460px, calc(100vh - 120px))',
                                                                    maxWidth: 'calc(100vw - 24px)',
                                                                    overflow: 'hidden',
                                                                    overscrollBehavior: 'contain',
                                                                    width: modelMenuWidth,
                                                                },
                                                            },
                                                        }}
                                                        transformOrigin={{ horizontal: 'left', vertical: 'bottom' }}
                                                    >
                                                        <Box
                                                            sx={{
                                                                borderBottom: `1px solid ${palette.border}`,
                                                                flexShrink: 0,
                                                                p: 1,
                                                            }}
                                                        >
                                                            <TextField
                                                                autoFocus
                                                                fullWidth
                                                                onChange={(event) => setModelMenuQuery(event.target.value)}
                                                                placeholder={t('aiAssistant.settings.searchModelPlaceholder')}
                                                                size="small"
                                                                slotProps={{
                                                                    input: {
                                                                        startAdornment: (
                                                                            <InputAdornment position="start">
                                                                                <Search
                                                                                    size={14}
                                                                                    style={{ color: palette.subtleText }}
                                                                                />
                                                                            </InputAdornment>
                                                                        ),
                                                                        endAdornment: modelMenuQuery ? (
                                                                            <InputAdornment position="end">
                                                                                <IconButton
                                                                                    aria-label={t('aiAssistant.settings.clearSearch')}
                                                                                    onClick={() => setModelMenuQuery('')}
                                                                                    size="small"
                                                                                    sx={{
                                                                                        borderRadius: 0,
                                                                                        color: palette.subtleText,
                                                                                        height: 22,
                                                                                        width: 22,
                                                                                    }}
                                                                                >
                                                                                    <X size={12} />
                                                                                </IconButton>
                                                                            </InputAdornment>
                                                                        ) : null,
                                                                    },
                                                                }}
                                                                sx={{ ...getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 34 }) }}
                                                                value={modelMenuQuery}
                                                            />
                                                        </Box>
                                                        <Box
                                                            sx={{
                                                                flex: 1,
                                                                minHeight: 0,
                                                                overflowY: 'auto',
                                                                scrollbarWidth: 'none',
                                                                '&::-webkit-scrollbar': { display: 'none' },
                                                            }}
                                                        >
                                                            {modelMenuGroups.length === 0 ? (
                                                                <Typography
                                                                    sx={{
                                                                        color: palette.subtleText,
                                                                        fontSize: 13,
                                                                        px: 1.5,
                                                                        py: 2.5,
                                                                        textAlign: 'center',
                                                                    }}
                                                                >
                                                                    {t('aiAssistant.settings.noMatchingModels')}
                                                                </Typography>
                                                            ) : null}
                                                            {modelMenuGroups.map((group) => (
                                                                <Fragment key={group.providerId}>
                                                                    <ListSubheader
                                                                        disableSticky
                                                                        sx={{
                                                                            backgroundColor: palette.panelBg,
                                                                            color: palette.subtleText,
                                                                            fontSize: 11.5,
                                                                            fontWeight: 600,
                                                                            lineHeight: 1.5,
                                                                            px: 1.5,
                                                                            py: 0.75,
                                                                        }}
                                                                    >
                                                                        {group.providerName}
                                                                    </ListSubheader>
                                                                    {group.models.map((model) => {
                                                                        const value = `${model.provider_id}/${model.id}`
                                                                        const selected = value === modelValue
                                                                        return (
                                                                            <MenuItem
                                                                                key={value}
                                                                                onClick={() => {
                                                                                    if (!selected) {
                                                                                        void handleModelChange(value)
                                                                                    }
                                                                                    setModelMenuQuery('')
                                                                                }}
                                                                                selected={selected}
                                                                                sx={{
                                                                                    borderRadius: 0,
                                                                                    color: palette.text,
                                                                                    display: 'flex',
                                                                                    fontSize: 13,
                                                                                    gap: 1,
                                                                                    minHeight: 32,
                                                                                    px: 1.25,
                                                                                    '&:hover': { backgroundColor: palette.panelSoft },
                                                                                    '&.Mui-selected': {
                                                                                        backgroundColor: palette.accentSoft,
                                                                                        '&:hover': { backgroundColor: palette.accentSoft },
                                                                                    },
                                                                                }}
                                                                            >
                                                                                <Box sx={{ alignItems: 'center', display: 'flex', flex: 1, gap: 0.75, minWidth: 0 }}>
                                                                                    <Typography sx={{ color: 'inherit', fontSize: 13, lineHeight: 1.4, minWidth: 0, whiteSpace: 'normal', wordBreak: 'break-word' }}>
                                                                                        {selected && activeVariant
                                                                                            ? `${formatModelName(model)} ${formatVariantLabel(activeVariant, t)}`
                                                                                            : formatModelName(model)}
                                                                                    </Typography>
                                                                                    {model.free ? (
                                                                                        <Typography component="span" sx={{ color: palette.accent, flexShrink: 0, fontSize: 12 }}>
                                                                                            {t('aiAssistant.settings.free')}
                                                                                        </Typography>
                                                                                    ) : null}
                                                                                </Box>
                                                                                {selected ? <Check size={14} style={{ flexShrink: 0 }} /> : null}
                                                                            </MenuItem>
                                                                        )
                                                                    })}
                                                                </Fragment>
                                                            ))}
                                                        </Box>
                                                        {selectedModelInfo?.variants?.length ? (
                                                            <>
                                                                <Divider sx={{ borderColor: palette.border }} />
                                                                <Box
                                                                    sx={{
                                                                        alignItems: 'center',
                                                                        display: 'flex',
                                                                        flexShrink: 0,
                                                                        gap: 0.5,
                                                                        justifyContent: 'space-around',
                                                                        px: 0.75,
                                                                        py: 0.75,
                                                                    }}
                                                                >
                                                                    {selectedModelInfo.variants.map((variantId) => {
                                                                        const active = variantId === activeVariant
                                                                        return (
                                                                            <Button
                                                                                aria-pressed={active}
                                                                                disabled={isStreaming}
                                                                                key={variantId}
                                                                                onClick={() => handleVariantChange(variantId)}
                                                                                size="small"
                                                                                sx={{
                                                                                    backgroundColor: active ? palette.accentSoft : 'transparent',
                                                                                    borderRadius: 0,
                                                                                    color: active ? palette.accent : palette.subtleText,
                                                                                    flex: '1 1 0',
                                                                                    fontSize: 12,
                                                                                    fontWeight: active ? 600 : 500,
                                                                                    minHeight: 26,
                                                                                    minWidth: 0,
                                                                                    px: 0.75,
                                                                                    textTransform: 'none',
                                                                                    '&:hover': {
                                                                                        backgroundColor: active ? palette.accentSoft : palette.panelSoft,
                                                                                        color: active ? palette.accent : palette.text,
                                                                                    },
                                                                                    '&.Mui-disabled': { color: palette.placeholderText },
                                                                                }}
                                                                            >
                                                                                {formatVariantLabel(variantId, t)}
                                                                            </Button>
                                                                        )
                                                                    })}
                                                                </Box>
                                                            </>
                                                        ) : null}
                                                        <Divider sx={{ borderColor: palette.border }} />
                                                        <MenuItem
                                                            onClick={() => {
                                                                setModelMenuAnchor(null)
                                                                setModelMenuQuery('')
                                                                navigateToSettings()
                                                            }}
                                                            sx={{
                                                                borderRadius: 0,
                                                                color: palette.text,
                                                                flexShrink: 0,
                                                                fontSize: 13,
                                                                minHeight: 34,
                                                                px: 1.25,
                                                                '&:hover': { backgroundColor: palette.panelSoft },
                                                            }}
                                                        >
                                                            <Settings size={14} style={{ marginRight: 8 }} />
                                                            {t('aiAssistant.configureModel')}
                                                        </MenuItem>
                                                    </Menu>
                                                </>
                                            ) : null}
                                        </Stack>
                                        {isStreaming ? (
                                            <Tooltip
                                                placement="top"
                                                slotProps={chatTooltipSlotProps}
                                                title={t('aiAssistant.stop')}
                                            >
                                                <span>
                                                    <IconButton
                                                        aria-label={t('aiAssistant.stop')}
                                                        onClick={stop}
                                                        size="small"
                                                        sx={stopButtonSx}
                                                    >
                                                        <Square fill="currentColor" size={12} />
                                                    </IconButton>
                                                </span>
                                            </Tooltip>
                                        ) : (
                                            <Tooltip
                                                placement="top"
                                                slotProps={chatTooltipSlotProps}
                                                title={t('aiAssistant.send')}
                                            >
                                                <span>
                                                    <IconButton
                                                        aria-label={t('aiAssistant.send')}
                                                        disabled={!canSubmit}
                                                        onClick={handleSend}
                                                        size="small"
                                                        sx={sendButtonSx}
                                                    >
                                                        <Send size={16} />
                                                    </IconButton>
                                                </span>
                                            </Tooltip>
                                        )}
                                    </Stack>
                                </Box>
                                {attachmentError ? (
                                    <Typography sx={{ color: palette.danger, fontSize: 12, mt: 0.75 }}>
                                        {attachmentError}
                                    </Typography>
                                ) : null}
                                {permissionModeErrorCode ? (
                                    <Typography sx={{ color: palette.danger, fontSize: 12, mt: 0.75 }}>
                                        {t(aiErrorMessageKey(permissionModeErrorCode), {
                                            defaultValue: t('aiAssistant.errors.generic'),
                                        })}
                                    </Typography>
                                ) : null}
                            </>
                        )}
                    </Box>
                </Box>
            </Box>

            <SurfaceDialog
                aria-labelledby="ai-rename-dialog-title"
                contentStrategy="viewport-fixed"
                darkMode={colorMode === 'dark'}
                onClose={() => {
                    if (!renamingSession) {
                        setRenameTarget(null)
                        setRenameErrorCode(null)
                    }
                }}
                open={Boolean(renameTarget) && dialogReady}
                paperSx={dialogPaperSx}
                scope={dialogScope}
                scopeRect={dialogScope === 'viewport' ? undefined : contentScopeRect}
                sx={dialogSx}
            >
                {renderDialogHeader(t('aiAssistant.renameTitle'), () => {
                    if (!renamingSession) {
                        setRenameTarget(null)
                        setRenameErrorCode(null)
                    }
                }, 'ai-rename-dialog-title')}
                <Box sx={{ borderBottom: `1px solid ${palette.border}`, px: 2.25, py: 2 }}>
                    <TextField
                        autoFocus
                        fullWidth
                        onChange={(event) => {
                            setRenameValue(event.target.value)
                            if (renameErrorCode) {
                                setRenameErrorCode(null)
                            }
                        }}
                        onKeyDown={(event) => {
                            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                                event.preventDefault()
                                void handleConfirmRename()
                            }
                        }}
                        placeholder={t('aiAssistant.renamePlaceholder')}
                        size="small"
                        sx={renameFieldSx}
                        value={renameValue}
                    />
                    {renameErrorCode ? (
                        <Typography sx={{ color: palette.danger, fontSize: 12, mt: 1 }}>
                            {t(aiErrorMessageKey(renameErrorCode), {
                                defaultValue: t('aiAssistant.errors.generic'),
                            })}
                        </Typography>
                    ) : null}
                </Box>
                <Box
                    sx={{
                        display: 'flex',
                        gap: 1,
                        justifyContent: 'flex-end',
                        px: 2.25,
                        py: 1.5,
                    }}
                >
                    <Button
                        disabled={renamingSession}
                        onClick={() => {
                            setRenameTarget(null)
                            setRenameErrorCode(null)
                        }}
                        variant="contained"
                        sx={dialogCancelButtonSx}
                    >
                        {t('aiAssistant.cancel')}
                    </Button>
                    <Button
                        disabled={renamingSession || !renameValue.trim()}
                        onClick={() => void handleConfirmRename()}
                        variant="contained"
                        sx={dialogPrimaryButtonSx}
                    >
                        {renamingSession ? t('aiAssistant.saving') : t('aiAssistant.save')}
                    </Button>
                </Box>
            </SurfaceDialog>

            <SurfaceDialog
                aria-labelledby="ai-batch-delete-dialog-title"
                contentStrategy="viewport-fixed"
                darkMode={colorMode === 'dark'}
                onClose={closeBatchDelete}
                open={batchDeleteOpen && dialogReady}
                paperSx={dialogPaperSx}
                scope={dialogScope}
                scopeRect={dialogScope === 'viewport' ? undefined : contentScopeRect}
                sx={dialogSx}
            >
                {renderDialogHeader(t('aiAssistant.deleteSelectedTitle'), closeBatchDelete, 'ai-batch-delete-dialog-title')}
                <Box sx={{ borderBottom: `1px solid ${palette.border}`, px: 2.25, py: 2 }}>
                    <Typography sx={{ color: palette.subtleText, fontSize: 14, lineHeight: 1.7 }}>
                        {t('aiAssistant.deleteSelectedDescription', { count: selectedSessionIds.length })}
                    </Typography>
                    {batchDeleteErrorCode ? (
                        <Typography sx={{ color: palette.danger, fontSize: 12, mt: 1 }}>
                            {t(aiErrorMessageKey(batchDeleteErrorCode), {
                                defaultValue: t('aiAssistant.errors.generic'),
                            })}
                        </Typography>
                    ) : null}
                </Box>
                <Box
                    sx={{
                        display: 'flex',
                        gap: 1,
                        justifyContent: 'flex-end',
                        px: 2.25,
                        py: 1.5,
                    }}
                >
                    <Button disabled={batchDeleting} onClick={closeBatchDelete} variant="contained" sx={dialogCancelButtonSx}>
                        {t('aiAssistant.cancel')}
                    </Button>
                    <Button
                        disabled={batchDeleting}
                        onClick={() => void handleConfirmBatchDelete()}
                        variant="contained"
                        sx={dialogDangerButtonSx}
                    >
                        {batchDeleting ? t('aiAssistant.deleting') : t('aiAssistant.delete')}
                    </Button>
                </Box>
            </SurfaceDialog>
        </Box>
    )
}
