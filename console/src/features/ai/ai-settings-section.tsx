import {
    Alert,
    Box,
    Button,
    Checkbox,
    CircularProgress,
    FormControl,
    IconButton,
    Menu,
    MenuItem,
    Select,
    Stack,
    Switch,
    TextField,
    Typography,
} from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, ChevronDown, ChevronRight, EllipsisVertical, Plus, RefreshCw, Search, X } from 'lucide-react'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { SurfaceDialog, SurfaceFeedbackToast } from '../../shared/design-system/standard-surfaces'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { getContentScopeContainer, useContentScopeRect } from '../../shared/hooks/useContentScopeRect'
import {
    AiApiError,
    aiErrorMessageKey,
    cancelAiIntegrationCommand,
    cancelAiIntegrationOAuth,
    completeAiIntegrationOAuth,
    connectAiIntegrationCommand,
    connectAiIntegrationExternal,
    connectAiIntegrationKey,
    connectAiIntegrationOAuth,
    deleteAiIntegration,
    fetchAiCustomProvider,
    fetchAiIntegrationCommandAttempt,
    fetchAiIntegrationOAuthAttempt,
    fetchAiIntegrations,
    fetchAiModels,
    updateAiCustomProvider,
    updateAiModelVisibility,
    type AiAttemptStatus,
    type AiFormField,
    type AiIntegration,
    type AiModel,
    type AiIntegrationMethod,
    type AiModelsResponse,
    type AiOAuthAttempt,
} from './ai-api'

type FormValue = string | number | boolean | string[]
type FormValues = Record<string, FormValue>

function whenMatches(field: AiFormField, values: FormValues) {
    if (!field.when || field.when.length === 0) {
        return true
    }
    return field.when.every((condition) => {
        const current = values[condition.key]
        const equal = String(current ?? '') === String(condition.value)
        return condition.op === 'eq' ? equal : !equal
    })
}

function buildInitialValues(fields?: AiFormField[]): FormValues {
    const values: FormValues = {}
    for (const field of fields ?? []) {
        if (field.default !== undefined) {
            values[field.key] = Array.isArray(field.default) ? [...field.default] : field.default
        } else if (field.options && field.options.length > 0) {
            values[field.key] = field.type === 'multiselect' ? [] : field.options[0].value
        } else if (field.type === 'boolean') {
            values[field.key] = false
        } else if (field.type === 'multiselect') {
            values[field.key] = []
        } else {
            values[field.key] = ''
        }
    }
    return values
}

function buildAnswer(fields: AiFormField[] | undefined, values: FormValues): Record<string, unknown> {
    const answer: Record<string, unknown> = {}
    for (const field of fields ?? []) {
        if (field.hidden) {
            const hiddenValue = values[field.key] ?? field.default
            if (hiddenValue !== undefined && hiddenValue !== '') {
                answer[field.key] = hiddenValue
            }
            continue
        }
        if (!whenMatches(field, values)) {
            continue
        }
        let value = values[field.key]
        if (value === undefined || value === '') {
            if (field.default !== undefined) {
                value = field.default
            } else {
                continue
            }
        }
        if (field.type === 'number' || field.type === 'integer') {
            const numeric = Number(value)
            if (!Number.isNaN(numeric)) {
                answer[field.key] = numeric
            }
            continue
        }
        if (field.type === 'boolean') {
            answer[field.key] = Boolean(value)
            continue
        }
        answer[field.key] = value
    }
    return answer
}

function findMissingRequired(fields: AiFormField[] | undefined, values: FormValues): string | null {
    for (const field of fields ?? []) {
        if (field.hidden || !field.required || !whenMatches(field, values)) {
            continue
        }
        const value = values[field.key]
        if (value === undefined || value === '' || (Array.isArray(value) && value.length === 0)) {
            return field.title || field.key
        }
    }
    return null
}

function methodFallbackLabel(type: AiIntegrationMethod['type'], t: (key: string) => string) {
    if (type === 'key') {
        return t('aiAssistant.settings.methodKey')
    }
    if (type === 'oauth') {
        return t('aiAssistant.settings.methodOAuth')
    }
    if (type === 'external') {
        return t('aiAssistant.settings.methodExternal')
    }
    if (type === 'command') {
        return t('aiAssistant.settings.methodCommand')
    }
    return type
}

function methodLabel(method: AiIntegrationMethod, t: (key: string) => string) {
    if (method.type === 'key' && method.label) {
        return method.label
    }
    if (method.type !== 'env' && method.type !== 'key' && method.label) {
        return method.label
    }
    return methodFallbackLabel(method.type, t)
}

export function AiSettingsSection() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const queryClient = useQueryClient()
    const fieldSx = getSurfaceFieldSx(palette, { borderRadius: 0 })
    const noticeSx = {
        backgroundColor: palette.panelBg,
        borderColor: palette.borderStrong,
        borderRadius: 0,
        color: palette.text,
        '& .MuiAlert-message': { color: palette.text },
    }
    const secondaryButtonSx = {
        borderColor: palette.borderStrong,
        borderRadius: 0,
        boxShadow: 'none',
        color: palette.text,
        fontWeight: 600,
        minHeight: 34,
        '&:hover': { backgroundColor: palette.panelSoft, borderColor: palette.accent },
    }
    const primaryButtonSx = {
        backgroundColor: palette.accent,
        borderRadius: 0,
        boxShadow: 'none',
        color: palette.accentContrast,
        fontWeight: 600,
        minHeight: 34,
        '&:hover': { backgroundColor: palette.accent, filter: 'brightness(0.94)', boxShadow: 'none' },
    }
    const dangerButtonSx = {
        ...primaryButtonSx,
        backgroundColor: '#dc2626',
        color: '#ffffff',
        '&:hover': { backgroundColor: '#b91c1c' },
    }
    const dialogFooterSx = {
        borderTop: `1px solid ${palette.border}`,
        display: 'flex',
        gap: 1,
        justifyContent: 'flex-end',
        mx: -2.25,
        mb: -2,
        mt: 0.5,
        px: 2.25,
        py: 1.5,
    }
    const menuDangerItemSx = {
        borderRadius: 0,
        color: palette.danger,
        fontSize: 13,
        minHeight: 34,
        '&:hover': { backgroundColor: palette.dangerSoft },
    }

    const integrationsQuery = useQuery({
        queryKey: ['ai-integrations'],
        queryFn: fetchAiIntegrations,
        retry: false,
        staleTime: 0,
        refetchOnWindowFocus: false,
    })
    const customProviderQuery = useQuery({
        queryKey: ['ai-custom-provider'],
        queryFn: fetchAiCustomProvider,
        retry: false,
        staleTime: 0,
        refetchOnWindowFocus: false,
    })
    const modelsQuery = useQuery({
        queryKey: ['ai-models'],
        queryFn: fetchAiModels,
        retry: false,
        staleTime: 0,
        refetchOnWindowFocus: false,
    })
    const contentScopeContainer = getContentScopeContainer()
    const { rect: contentScopeRect } = useContentScopeRect(contentScopeContainer)
    const dialogReady = Boolean(contentScopeRect)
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

    const [feedback, setFeedback] = useState<{ severity: 'success' | 'error'; message: string } | null>(null)
    const [providerMenu, setProviderMenu] = useState<{ anchor: HTMLElement; providerId: string } | null>(null)
    const [dialogOpen, setDialogOpen] = useState(false)
    const [search, setSearch] = useState('')
    const [selectedIntegrationId, setSelectedIntegrationId] = useState<string | null>(null)
    const [methodIndex, setMethodIndex] = useState(0)
    const [methodValues, setMethodValues] = useState<FormValues>({})
    const [apiKey, setApiKey] = useState('')
    const [connectionLabel, setConnectionLabel] = useState('')
    const [connecting, setConnecting] = useState(false)
    const [connectingMessage, setConnectingMessage] = useState<string | null>(null)
    const [connectError, setConnectError] = useState<string | null>(null)
    const [oauthAttempt, setOauthAttempt] = useState<AiOAuthAttempt | null>(null)
    const [oauthStatus, setOauthStatus] = useState<AiAttemptStatus | null>(null)
    const [oauthCode, setOauthCode] = useState('')
    const [commandAttemptId, setCommandAttemptId] = useState<string | null>(null)
    const [commandStatus, setCommandStatus] = useState<AiAttemptStatus | null>(null)
    const [collapsedProviders, setCollapsedProviders] = useState<Record<string, boolean>>({})
    const [pendingModelKeys, setPendingModelKeys] = useState<string[]>([])
    const [deleteProviderTarget, setDeleteProviderTarget] = useState<{
        providerId: string
        providerName: string
    } | null>(null)
    const [deletingProvider, setDeletingProvider] = useState(false)
    const [deleteProviderError, setDeleteProviderError] = useState<string | null>(null)
    const [customBaseUrl, setCustomBaseUrl] = useState('')
    const [customModelId, setCustomModelId] = useState('')
    const [customModelName, setCustomModelName] = useState('')
    const [customApiKey, setCustomApiKey] = useState('')

    useEffect(() => {
        const custom = customProviderQuery.data
        setCustomBaseUrl(custom?.base_url ?? '')
        setCustomModelId(custom?.model_id ?? '')
        setCustomModelName(custom?.model_name ?? '')
        setCustomApiKey('')
    }, [customProviderQuery.data])

    const integrations = useMemo(() => {
        const list = (integrationsQuery.data ?? []).map((item) =>
            item.id === 'custom' ? { ...item, name: t('aiAssistant.settings.customProvider') } : item,
        )
        if (list.some((item) => item.id === 'custom')) {
            return list
        }
        const customEntry: AiIntegration = {
            id: 'custom',
            name: t('aiAssistant.settings.customProvider'),
            methods: [],
            connections: [],
        }
        return [customEntry, ...list]
    }, [integrationsQuery.data, t])

    const visibleMethods = useCallback((integration: AiIntegration | null): AiIntegrationMethod[] => {
        if (!integration || integration.id === 'custom') {
            return []
        }
        return integration.methods.filter((method) => method.type !== 'env')
    }, [])

    const selectedIntegration = useMemo(
        () => integrations.find((item) => item.id === selectedIntegrationId) ?? null,
        [integrations, selectedIntegrationId],
    )
    const selectableMethods = useMemo(
        () => visibleMethods(selectedIntegration),
        [selectedIntegration, visibleMethods],
    )
    const selectedMethod = selectableMethods[methodIndex] ?? selectableMethods[0] ?? null

    const catalogEntries = useMemo(() => {
        const keyword = search.trim().toLowerCase()
        return integrations.filter((integration) => {
            if (integration.id !== 'custom' && visibleMethods(integration).length === 0) {
                return false
            }
            if (!keyword) {
                return true
            }
            return (
                integration.name.toLowerCase().includes(keyword) ||
                integration.id.toLowerCase().includes(keyword)
            )
        })
    }, [integrations, search, visibleMethods])

    const providerName = useCallback(
        (providerId: string) => integrations.find((item) => item.id === providerId)?.name || providerId,
        [integrations],
    )

    const modelGroups = useMemo(() => {
        const grouped = new Map<string, { providerId: string; name: string; models: AiModel[] }>()
        for (const model of modelsQuery.data?.models ?? []) {
            const existing = grouped.get(model.provider_id)
            if (existing) {
                existing.models.push(model)
            } else {
                grouped.set(model.provider_id, {
                    providerId: model.provider_id,
                    name: providerName(model.provider_id),
                    models: [model],
                })
            }
        }
        for (const integration of integrations) {
            const connected = integration.connections.some(
                (connection) => connection.type === 'credential' && Boolean(connection.id),
            )
            if (connected && !grouped.has(integration.id)) {
                grouped.set(integration.id, {
                    providerId: integration.id,
                    name: integration.name,
                    models: [],
                })
            }
        }
        return Array.from(grouped.values()).sort((left, right) => left.name.localeCompare(right.name))
    }, [integrations, modelsQuery.data, providerName])

    const providerCanDelete = useCallback(
        (providerId: string) => {
            if (providerId === 'custom') {
                return true
            }
            const integration = integrations.find((item) => item.id === providerId)
            return Boolean(
                integration?.connections.some(
                    (connection) => connection.type === 'credential' && Boolean(connection.id),
                ),
            )
        },
        [integrations],
    )
    const menuCanDelete = providerMenu ? providerCanDelete(providerMenu.providerId) : false

    const invalidateProviderData = useCallback(async () => {
        await Promise.all([
            queryClient.invalidateQueries({ queryKey: ['ai-integrations'] }),
            queryClient.invalidateQueries({ queryKey: ['ai-models'] }),
            queryClient.invalidateQueries({ queryKey: ['ai-custom-provider'] }),
        ])
    }, [queryClient])

    const finishConnectSuccess = useCallback(
        (message: string) => {
            setDialogOpen(false)
            setSelectedIntegrationId(null)
            setOauthAttempt(null)
            setOauthStatus(null)
            setCommandAttemptId(null)
            setCommandStatus(null)
            setConnectError(null)
            setConnecting(false)
            setConnectingMessage(null)
            setFeedback({ severity: 'success', message })
            void invalidateProviderData()
        },
        [invalidateProviderData],
    )

    const resetDialogState = useCallback(() => {
        setSelectedIntegrationId(null)
        setSearch('')
        setMethodIndex(0)
        setMethodValues({})
        setApiKey('')
        setConnectionLabel('')
        setConnectError(null)
        setConnecting(false)
        setConnectingMessage(null)
        setOauthAttempt(null)
        setOauthStatus(null)
        setOauthCode('')
        setCommandAttemptId(null)
        setCommandStatus(null)
    }, [])

    const closeDialog = useCallback(() => {
        if (oauthAttempt && selectedIntegrationId) {
            void cancelAiIntegrationOAuth(selectedIntegrationId, oauthAttempt.attemptID).catch(() => undefined)
        }
        if (commandAttemptId && selectedIntegrationId) {
            void cancelAiIntegrationCommand(selectedIntegrationId, commandAttemptId).catch(() => undefined)
        }
        setDialogOpen(false)
        resetDialogState()
    }, [commandAttemptId, oauthAttempt, resetDialogState, selectedIntegrationId])

    const selectIntegration = useCallback(
        (integration: AiIntegration) => {
            setSelectedIntegrationId(integration.id)
            setMethodIndex(0)
            setConnectError(null)
            setOauthAttempt(null)
            setOauthStatus(null)
            setCommandAttemptId(null)
            setCommandStatus(null)
            setConnecting(false)
            setConnectingMessage(null)
            setSearch('')
            const methods = visibleMethods(integration)
            const firstMethod = methods[0] ?? null
            setMethodValues(firstMethod && 'form' in firstMethod ? buildInitialValues(firstMethod.form) : {})
            setApiKey('')
            setConnectionLabel('')
        },
        [visibleMethods],
    )

    const selectMethod = useCallback((index: number) => {
        const method = selectableMethods[index] ?? null
        setMethodIndex(index)
        setConnectError(null)
        setOauthAttempt(null)
        setOauthStatus(null)
        setOauthCode('')
        setCommandAttemptId(null)
        setCommandStatus(null)
        setConnecting(false)
        setConnectingMessage(null)
        setMethodValues(method && 'form' in method ? buildInitialValues(method.form) : {})
    }, [selectableMethods])

    const updateFieldValue = useCallback((key: string, value: FormValue) => {
        setMethodValues((previous) => ({ ...previous, [key]: value }))
    }, [])

    useEffect(() => {
        if (!dialogOpen || !selectedIntegrationId || !oauthAttempt) {
            return
        }
        if (oauthStatus && oauthStatus.status !== 'pending') {
            return
        }
        let cancelled = false
        const poll = async () => {
            try {
                const status = await fetchAiIntegrationOAuthAttempt(
                    selectedIntegrationId,
                    oauthAttempt.attemptID,
                )
                if (cancelled) {
                    return
                }
                setOauthStatus(status)
                if (status.status === 'complete') {
                    finishConnectSuccess(t('aiAssistant.settings.connectedSuccess'))
                } else if (status.status === 'failed') {
                    setConnectError(status.message || t('aiAssistant.settings.oauthFailed'))
                    setConnecting(false)
                    setConnectingMessage(null)
                } else if (status.status === 'expired') {
                    setConnectError(t('aiAssistant.settings.oauthExpired'))
                    setConnecting(false)
                    setConnectingMessage(null)
                }
            } catch {
                // Keep polling; transient failures should not cancel the flow.
            }
        }
        const timer = window.setInterval(() => void poll(), 1500)
        void poll()
        return () => {
            cancelled = true
            window.clearInterval(timer)
        }
    }, [dialogOpen, finishConnectSuccess, oauthAttempt, oauthStatus, selectedIntegrationId, t])

    useEffect(() => {
        if (!dialogOpen || !selectedIntegrationId || !commandAttemptId) {
            return
        }
        if (commandStatus && commandStatus.status !== 'pending') {
            return
        }
        let cancelled = false
        const poll = async () => {
            try {
                const status = await fetchAiIntegrationCommandAttempt(
                    selectedIntegrationId,
                    commandAttemptId,
                )
                if (cancelled) {
                    return
                }
                setCommandStatus(status)
                if (status.status === 'complete') {
                    finishConnectSuccess(t('aiAssistant.settings.connectedSuccess'))
                } else if (status.status === 'failed' || status.status === 'expired') {
                    setConnectError(status.message || t('aiAssistant.settings.oauthFailed'))
                    setConnecting(false)
                    setConnectingMessage(null)
                }
            } catch {
                // Keep polling; transient failures should not cancel the flow.
            }
        }
        const timer = window.setInterval(() => void poll(), 1500)
        void poll()
        return () => {
            cancelled = true
            window.clearInterval(timer)
        }
    }, [commandAttemptId, commandStatus, dialogOpen, finishConnectSuccess, selectedIntegrationId, t])

    const handleConnect = useCallback(async () => {
        if (!selectedIntegration || !selectedMethod) {
            return
        }
        setConnectError(null)
        if (selectedMethod.type === 'key') {
            if (!apiKey.trim()) {
                setConnectError(t('aiAssistant.settings.apiKeyRequired'))
                return
            }
            const missing = findMissingRequired(selectedMethod.form, methodValues)
            if (missing) {
                setConnectError(t('aiAssistant.settings.requiredField', { field: missing }))
                return
            }
            const answer = buildAnswer(selectedMethod.form, methodValues)
            setConnecting(true)
            setConnectingMessage(t('aiAssistant.settings.connecting'))
            try {
                await connectAiIntegrationKey(selectedIntegration.id, {
                    key: apiKey.trim(),
                    ...(Object.keys(answer).length > 0 ? { answer } : {}),
                    ...(connectionLabel.trim() ? { label: connectionLabel.trim() } : {}),
                })
                finishConnectSuccess(t('aiAssistant.settings.connectedSuccess'))
            } catch (error) {
                setConnectError(
                    t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
                )
                setConnecting(false)
                setConnectingMessage(null)
            }
            return
        }
        if (selectedMethod.type === 'oauth') {
            const missing = findMissingRequired(selectedMethod.form, methodValues)
            if (missing) {
                setConnectError(t('aiAssistant.settings.requiredField', { field: missing }))
                return
            }
            const answer = buildAnswer(selectedMethod.form, methodValues)
            setConnecting(true)
            setConnectingMessage(t('aiAssistant.settings.oauthWaiting'))
            try {
                const attempt = await connectAiIntegrationOAuth(selectedIntegration.id, {
                    method_id: selectedMethod.id,
                    ...(Object.keys(answer).length > 0 ? { answer } : {}),
                    ...(connectionLabel.trim() ? { label: connectionLabel.trim() } : {}),
                })
                setOauthAttempt(attempt)
                setOauthStatus({ status: 'pending' })
            } catch (error) {
                setConnectError(
                    t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
                )
                setConnecting(false)
                setConnectingMessage(null)
            }
            return
        }
        if (selectedMethod.type === 'external') {
            const missing = findMissingRequired(selectedMethod.form, methodValues)
            if (missing) {
                setConnectError(t('aiAssistant.settings.requiredField', { field: missing }))
                return
            }
            const answer = buildAnswer(selectedMethod.form, methodValues)
            setConnecting(true)
            setConnectingMessage(t('aiAssistant.settings.connecting'))
            try {
                await connectAiIntegrationExternal(selectedIntegration.id, {
                    method_id: selectedMethod.id,
                    ...(Object.keys(answer).length > 0 ? { answer } : {}),
                    ...(connectionLabel.trim() ? { label: connectionLabel.trim() } : {}),
                })
                finishConnectSuccess(t('aiAssistant.settings.connectedSuccess'))
            } catch (error) {
                setConnectError(
                    t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
                )
                setConnecting(false)
                setConnectingMessage(null)
            }
            return
        }
        if (selectedMethod.type === 'command') {
            setConnecting(true)
            setConnectingMessage(t('aiAssistant.settings.commandWaiting'))
            try {
                const attempt = await connectAiIntegrationCommand(selectedIntegration.id, {
                    method_id: selectedMethod.id,
                    ...(connectionLabel.trim() ? { label: connectionLabel.trim() } : {}),
                })
                setCommandAttemptId(attempt.attemptID)
                setCommandStatus({ status: 'pending' })
            } catch (error) {
                setConnectError(
                    t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
                )
                setConnecting(false)
                setConnectingMessage(null)
            }
        }
    }, [
        apiKey,
        connectionLabel,
        finishConnectSuccess,
        methodValues,
        selectedIntegration,
        selectedMethod,
        t,
    ])

    const handleCompleteOAuth = useCallback(async () => {
        if (!selectedIntegrationId || !oauthAttempt) {
            return
        }
        setConnectError(null)
        setConnectingMessage(t('aiAssistant.settings.oauthWaiting'))
        try {
            await completeAiIntegrationOAuth(selectedIntegrationId, oauthAttempt.attemptID, oauthCode)
            const status = await fetchAiIntegrationOAuthAttempt(selectedIntegrationId, oauthAttempt.attemptID)
            setOauthStatus(status)
            if (status.status === 'complete') {
                finishConnectSuccess(t('aiAssistant.settings.connectedSuccess'))
            } else if (status.status === 'failed' || status.status === 'expired') {
                setConnectError(
                    status.message ||
                    t(
                        status.status === 'expired'
                            ? 'aiAssistant.settings.oauthExpired'
                            : 'aiAssistant.settings.oauthFailed',
                    ),
                )
                setConnecting(false)
                setConnectingMessage(null)
            }
        } catch (error) {
            setConnectError(
                t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
            )
            setConnecting(false)
            setConnectingMessage(null)
        }
    }, [finishConnectSuccess, oauthAttempt, oauthCode, selectedIntegrationId, t])

    const handleCancelOAuth = useCallback(() => {
        if (selectedIntegrationId && oauthAttempt) {
            void cancelAiIntegrationOAuth(selectedIntegrationId, oauthAttempt.attemptID).catch(() => undefined)
        }
        setOauthAttempt(null)
        setOauthStatus(null)
        setOauthCode('')
        setConnecting(false)
        setConnectingMessage(null)
        setConnectError(null)
    }, [oauthAttempt, selectedIntegrationId])

    const handleCancelCommand = useCallback(() => {
        if (selectedIntegrationId && commandAttemptId) {
            void cancelAiIntegrationCommand(selectedIntegrationId, commandAttemptId).catch(() => undefined)
        }
        setCommandAttemptId(null)
        setCommandStatus(null)
        setConnecting(false)
        setConnectingMessage(null)
        setConnectError(null)
    }, [commandAttemptId, selectedIntegrationId])

    const handleSaveCustomProvider = useCallback(async () => {
        const baseUrl = customBaseUrl.trim()
        const modelId = customModelId.trim()
        if (!baseUrl || !modelId) {
            setConnectError(t('aiAssistant.settings.providerInvalid'))
            return
        }
        setConnecting(true)
        setConnectingMessage(t('aiAssistant.settings.savingProvider'))
        setConnectError(null)
        try {
            await updateAiCustomProvider({
                base_url: baseUrl,
                model_id: modelId,
                model_name: customModelName.trim() || undefined,
                api_key: customApiKey.trim() || undefined,
            })
            setCustomApiKey('')
            finishConnectSuccess(t('aiAssistant.settings.providerSaved'))
        } catch (error) {
            setConnectError(
                t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
            )
            setConnecting(false)
            setConnectingMessage(null)
        }
    }, [customApiKey, customBaseUrl, customModelId, customModelName, finishConnectSuccess, t])

    const handleModelVisibility = useCallback(
        async (model: AiModel, enabled: boolean) => {
            const key = `${model.provider_id}/${model.id}`
            setPendingModelKeys((previous) => (previous.includes(key) ? previous : [...previous, key]))
            setFeedback(null)
            queryClient.setQueryData<AiModelsResponse>(['ai-models'], (previous) =>
                previous
                    ? {
                        ...previous,
                        models: previous.models.map((item) =>
                            item.provider_id === model.provider_id && item.id === model.id
                                ? { ...item, enabled }
                                : item,
                        ),
                    }
                    : previous,
            )
            try {
                const payload = await updateAiModelVisibility({
                    provider_id: model.provider_id,
                    model_id: model.id,
                    enabled,
                })
                queryClient.setQueryData(['ai-models'], payload)
            } catch (error) {
                setFeedback({
                    severity: 'error',
                    message: t(
                        error instanceof AiApiError
                            ? aiErrorMessageKey(error.code)
                            : 'aiAssistant.errors.generic',
                    ),
                })
                void queryClient.invalidateQueries({ queryKey: ['ai-models'] })
            } finally {
                setPendingModelKeys((previous) => previous.filter((item) => item !== key))
            }
        },
        [queryClient, t],
    )

    const handleDeleteProvider = useCallback(async () => {
        if (!deleteProviderTarget) {
            return
        }
        setDeletingProvider(true)
        setDeleteProviderError(null)
        try {
            await deleteAiIntegration(deleteProviderTarget.providerId)
            setDeleteProviderTarget(null)
            setFeedback({ severity: 'success', message: t('aiAssistant.settings.providerDeleted') })
            await invalidateProviderData()
        } catch (error) {
            setDeleteProviderError(
                t(error instanceof AiApiError ? aiErrorMessageKey(error.code) : 'aiAssistant.errors.generic'),
            )
        } finally {
            setDeletingProvider(false)
        }
    }, [deleteProviderTarget, invalidateProviderData, t])

    const renderFieldLabel = (label: string, required = false) => (
        <Typography className="settings-form-label" sx={{ display: 'block', mb: 0.5 }}>
            {label}
            {required ? <span className="settings-field-required">*</span> : null}
        </Typography>
    )

    const renderFieldDescription = (description?: string) =>
        description ? (
            <Typography sx={{ color: palette.subtleText, fontSize: 12, lineHeight: 1.5, mt: 0.5 }}>
                {description}
            </Typography>
        ) : null

    const renderFormField = (field: AiFormField) => {
        if (field.hidden || !whenMatches(field, methodValues)) {
            return null
        }
        const label = field.title || field.key
        const value = methodValues[field.key]
        if (field.type === 'multiselect') {
            const selected = Array.isArray(value) ? value : []
            const options = field.options ?? []
            return (
                <Box key={field.key}>
                    {renderFieldLabel(label, field.required)}
                    <FormControl fullWidth size="small" sx={fieldSx}>
                        <Select
                            multiple
                            onChange={(event) =>
                                updateFieldValue(
                                    field.key,
                                    typeof event.target.value === 'string'
                                        ? [event.target.value]
                                        : (event.target.value as string[]),
                                )
                            }
                            renderValue={(selectedValues) =>
                                selectedValues
                                    .map(
                                        (item) =>
                                            options.find((option) => option.value === item)?.label ?? item,
                                    )
                                    .join(', ')
                            }
                            value={selected}
                        >
                            {options.map((option) => (
                                <MenuItem key={option.value} value={option.value}>
                                    <Checkbox checked={selected.includes(option.value)} size="small" />
                                    {option.label}
                                </MenuItem>
                            ))}
                        </Select>
                    </FormControl>
                    {renderFieldDescription(field.description)}
                </Box>
            )
        }
        if (field.type === 'boolean') {
            return (
                <Box key={field.key}>
                    {renderFieldLabel(label, field.required)}
                    <FormControl fullWidth size="small" sx={fieldSx}>
                        <Select
                            onChange={(event) => updateFieldValue(field.key, event.target.value === 'true')}
                            value={value === undefined ? '' : String(Boolean(value))}
                        >
                            <MenuItem value="true">{t('aiAssistant.settings.yes')}</MenuItem>
                            <MenuItem value="false">{t('aiAssistant.settings.no')}</MenuItem>
                        </Select>
                    </FormControl>
                    {renderFieldDescription(field.description)}
                </Box>
            )
        }
        if (field.options && field.options.length > 0 && !field.custom) {
            return (
                <Box key={field.key}>
                    {renderFieldLabel(label, field.required)}
                    <FormControl fullWidth size="small" sx={fieldSx}>
                        <Select
                            onChange={(event) => updateFieldValue(field.key, String(event.target.value))}
                            value={value === undefined ? '' : String(value)}
                        >
                            {field.options.map((option) => (
                                <MenuItem key={option.value} value={option.value}>
                                    {option.label}
                                </MenuItem>
                            ))}
                        </Select>
                    </FormControl>
                    {renderFieldDescription(field.description)}
                </Box>
            )
        }
        const isNumeric = field.type === 'number' || field.type === 'integer'
        return (
            <Box key={field.key}>
                {renderFieldLabel(label, field.required)}
                <TextField
                    fullWidth
                    onChange={(event) => updateFieldValue(field.key, event.target.value)}
                    placeholder={field.placeholder || label}
                    size="small"
                    sx={fieldSx}
                    type={isNumeric ? 'number' : 'text'}
                    value={value === undefined || Array.isArray(value) || typeof value === 'boolean' ? '' : String(value)}
                />
                {renderFieldDescription(field.description)}
            </Box>
        )
    }

    const renderModelGroups = () => {
        if (modelsQuery.isLoading || integrationsQuery.isLoading) {
            return (
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', py: 2 }}>
                    <CircularProgress size={16} sx={{ color: palette.subtleText }} />
                    <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                        {t('aiAssistant.settings.providersLoading')}
                    </Typography>
                </Stack>
            )
        }
        if (modelGroups.length === 0) {
            return (
                <Box
                    sx={{
                        backgroundColor: palette.panelSoft,
                        border: `1px dashed ${palette.borderStrong}`,
                        px: 2,
                        py: 2.5,
                    }}
                >
                    <Typography sx={{ color: palette.text, fontSize: 13, fontWeight: 600 }}>
                        {t('aiAssistant.settings.noModels')}
                    </Typography>
                    <Typography sx={{ color: palette.subtleText, fontSize: 12.5, mt: 0.5 }}>
                        {t('aiAssistant.settings.noModelsHint')}
                    </Typography>
                </Box>
            )
        }
        return (
            <Stack spacing={2}>
                {modelGroups.map((group) => {
                    const collapsed = Boolean(collapsedProviders[group.providerId])
                    return (
                        <Box key={group.providerId}>
                            <Stack
                                direction="row"
                                spacing={1}
                                sx={{
                                    alignItems: 'center',
                                    justifyContent: 'space-between',
                                    mb: collapsed ? 0 : 0.75,
                                    px: 0.25,
                                }}
                            >
                                <Box
                                    aria-expanded={!collapsed}
                                    component="button"
                                    onClick={() =>
                                        setCollapsedProviders((previous) => ({
                                            ...previous,
                                            [group.providerId]: !previous[group.providerId],
                                        }))
                                    }
                                    type="button"
                                    sx={{
                                        alignItems: 'center',
                                        background: 'none',
                                        border: 'none',
                                        cursor: 'pointer',
                                        display: 'flex',
                                        flex: 1,
                                        gap: 0.75,
                                        minWidth: 0,
                                        p: 0,
                                        textAlign: 'left',
                                    }}
                                >
                                    <ChevronDown
                                        size={15}
                                        style={{
                                            color: palette.subtleText,
                                            flexShrink: 0,
                                            transform: collapsed ? 'rotate(-90deg)' : 'rotate(0deg)',
                                            transition: 'transform 120ms ease',
                                        }}
                                    />
                                    <Typography noWrap sx={{ color: palette.text, fontSize: 14, fontWeight: 600 }}>
                                        {group.name}
                                    </Typography>
                                </Box>
                                {providerCanDelete(group.providerId) ? (
                                    <IconButton
                                        aria-label={t('aiAssistant.settings.providerActions')}
                                        onClick={(event) =>
                                            setProviderMenu({ anchor: event.currentTarget, providerId: group.providerId })
                                        }
                                        size="small"
                                        sx={{
                                            borderRadius: 0,
                                            color: palette.subtleText,
                                            height: 26,
                                            width: 26,
                                            '&:hover': { backgroundColor: palette.panelHover, color: palette.text },
                                        }}
                                    >
                                        <EllipsisVertical size={15} />
                                    </IconButton>
                                ) : null}
                            </Stack>
                            {!collapsed ? (
                                <Box sx={{ backgroundColor: palette.panelBg, border: `1px solid ${palette.border}` }}>
                                    {group.models.length === 0 ? (
                                        <Typography sx={{ color: palette.subtleText, fontSize: 12.5, px: 1.75, py: 1.25 }}>
                                            {t('aiAssistant.settings.noProviderModels')}
                                        </Typography>
                                    ) : (
                                        group.models.map((model, index) => {
                                            const modelKey = `${model.provider_id}/${model.id}`
                                            const pending = pendingModelKeys.includes(modelKey)
                                            return (
                                                <Box
                                                    key={modelKey}
                                                    sx={{
                                                        alignItems: 'center',
                                                        borderTop:
                                                            index === 0 ? 'none' : `1px solid ${palette.border}`,
                                                        display: 'flex',
                                                        gap: 1,
                                                        justifyContent: 'space-between',
                                                        minHeight: 44,
                                                        opacity: model.enabled ? 1 : 0.72,
                                                        px: 1.75,
                                                        py: 0.75,
                                                    }}
                                                >
                                                    <Typography noWrap sx={{ color: palette.text, fontSize: 13.5, minWidth: 0 }}>
                                                        {model.name}
                                                    </Typography>
                                                    <Switch
                                                        checked={model.enabled}
                                                        disabled={pending}
                                                        slotProps={{ input: { 'aria-label': model.name } }}
                                                        onChange={(event) =>
                                                            void handleModelVisibility(model, event.target.checked)
                                                        }
                                                        size="small"
                                                        sx={{
                                                            flexShrink: 0,
                                                            '& .MuiSwitch-switchBase.Mui-checked': {
                                                                color: palette.accent,
                                                            },
                                                            '& .MuiSwitch-switchBase.Mui-checked + .MuiSwitch-track': {
                                                                backgroundColor: palette.accent,
                                                                opacity: 1,
                                                            },
                                                        }}
                                                    />
                                                </Box>
                                            )
                                        })
                                    )}
                                </Box>
                            ) : null}
                        </Box>
                    )
                })}
            </Stack>
        )
    }

    const renderConnectBody = () => {
        if (!selectedIntegration) {
            return null
        }
        if (selectedIntegration.id === 'custom') {
            return (
                <Stack spacing={1.5}>
                    <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.7 }}>
                        {t('aiAssistant.settings.customProviderHelper')}
                    </Typography>
                    <Box>
                        {renderFieldLabel(t('aiAssistant.settings.baseUrl'), true)}
                        <TextField
                            disabled={connecting}
                            fullWidth
                            onChange={(event) => setCustomBaseUrl(event.target.value)}
                            placeholder="https://api.example.com/v1"
                            size="small"
                            sx={fieldSx}
                            value={customBaseUrl}
                        />
                    </Box>
                    <Box>
                        {renderFieldLabel(t('aiAssistant.settings.modelId'), true)}
                        <TextField
                            disabled={connecting}
                            fullWidth
                            onChange={(event) => setCustomModelId(event.target.value)}
                            placeholder={t('aiAssistant.settings.modelId')}
                            size="small"
                            sx={fieldSx}
                            value={customModelId}
                        />
                    </Box>
                    <Box>
                        {renderFieldLabel(t('aiAssistant.settings.modelName'))}
                        <TextField
                            disabled={connecting}
                            fullWidth
                            onChange={(event) => setCustomModelName(event.target.value)}
                            placeholder={t('aiAssistant.settings.modelName')}
                            size="small"
                            sx={fieldSx}
                            value={customModelName}
                        />
                    </Box>
                    <Box>
                        {renderFieldLabel(t('aiAssistant.settings.apiKey'))}
                        <TextField
                            disabled={connecting}
                            fullWidth
                            onChange={(event) => setCustomApiKey(event.target.value)}
                            placeholder={
                                customProviderQuery.data?.api_key_configured
                                    ? t('aiAssistant.settings.apiKeyKeep')
                                    : t('aiAssistant.settings.apiKeyPlaceholder')
                            }
                            size="small"
                            sx={fieldSx}
                            type="password"
                            value={customApiKey}
                        />
                    </Box>
                    {connectError ? (
                        <Alert severity="error" variant="outlined" sx={noticeSx}>
                            {connectError}
                        </Alert>
                    ) : null}
                    <Stack direction="row" spacing={1} sx={dialogFooterSx}>
                        <Button
                            disabled={connecting}
                            onClick={closeDialog}
                            size="small"
                            sx={secondaryButtonSx}
                            variant="outlined"
                        >
                            {t('aiAssistant.cancel')}
                        </Button>
                        <Button
                            disabled={connecting}
                            onClick={() => void handleSaveCustomProvider()}
                            size="small"
                            sx={primaryButtonSx}
                            variant="contained"
                        >
                            {connecting
                                ? t('aiAssistant.settings.savingProvider')
                                : t('aiAssistant.settings.saveProvider')}
                        </Button>
                    </Stack>
                </Stack>
            )
        }
        if (selectableMethods.length === 0) {
            return (
                <Alert severity="warning" variant="outlined" sx={noticeSx}>
                    {t('aiAssistant.settings.unavailable')}
                </Alert>
            )
        }
        const busy = connecting || Boolean(oauthAttempt) || Boolean(commandAttemptId)
        return (
            <Stack spacing={1.5}>
                {selectableMethods.length > 1 && !busy ? (
                    <Stack spacing={0.75}>
                        <Typography sx={{ color: palette.text, fontSize: 13, fontWeight: 600 }}>
                            {t('aiAssistant.settings.chooseMethod')}
                        </Typography>
                        <Stack direction="row" spacing={0.75} sx={{ flexWrap: 'wrap', gap: 0.75 }}>
                            {selectableMethods.map((method, index) => (
                                <Button
                                    key={`${method.type}-${'id' in method ? method.id : index}`}
                                    onClick={() => selectMethod(index)}
                                    size="small"
                                    sx={{
                                        backgroundColor: index === methodIndex ? palette.accentSoft : palette.panelBg,
                                        border: `1px solid ${index === methodIndex ? palette.accent : palette.border}`,
                                        borderRadius: 0,
                                        color: index === methodIndex ? palette.text : palette.subtleText,
                                        fontSize: 12.5,
                                        fontWeight: 500,
                                        textTransform: 'none',
                                        '&:hover': {
                                            backgroundColor: index === methodIndex ? palette.accentSoft : palette.panelSoft,
                                        },
                                    }}
                                    variant="outlined"
                                >
                                    {methodLabel(method, t)}
                                </Button>
                            ))}
                        </Stack>
                    </Stack>
                ) : null}
                {selectedMethod?.type === 'key' ? (
                    <>
                        <Box>
                            {renderFieldLabel(t('aiAssistant.settings.apiKeyLabel'), true)}
                            <TextField
                                disabled={connecting}
                                fullWidth
                                onChange={(event) => setApiKey(event.target.value)}
                                placeholder={t('aiAssistant.settings.apiKeyPlaceholder')}
                                size="small"
                                sx={fieldSx}
                                type="password"
                                value={apiKey}
                            />
                        </Box>
                        {(selectedMethod.form ?? []).map((field) => renderFormField(field))}
                    </>
                ) : null}
                {selectedMethod?.type === 'oauth' ? (
                    <>
                        {(selectedMethod.form ?? []).map((field) => renderFormField(field))}
                        {oauthAttempt ? (
                            <Box
                                sx={{
                                    backgroundColor: palette.panelSoft,
                                    border: `1px solid ${palette.border}`,
                                    p: 1.5,
                                }}
                            >
                                <Stack spacing={1}>
                                    {oauthAttempt.notice ? (
                                        <Typography sx={{ color: palette.text, fontSize: 13 }}>
                                            {oauthAttempt.notice}
                                        </Typography>
                                    ) : null}
                                    {oauthAttempt.instructions ? (
                                        <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.6 }}>
                                            {oauthAttempt.instructions}
                                        </Typography>
                                    ) : null}
                                    {oauthAttempt.url ? (
                                        <Button
                                            component="a"
                                            href={oauthAttempt.url}
                                            rel="noopener noreferrer"
                                            size="small"
                                            sx={{ ...secondaryButtonSx, alignSelf: 'flex-start' }}
                                            target="_blank"
                                            variant="outlined"
                                        >
                                            {t('aiAssistant.settings.oauthOpenLink')}
                                        </Button>
                                    ) : null}
                                    {oauthAttempt.mode === 'code' || oauthAttempt.paste ? (
                                        <>
                                            <Box>
                                                {renderFieldLabel(t('aiAssistant.settings.oauthCodeLabel'))}
                                                <TextField
                                                    fullWidth
                                                    onChange={(event) => setOauthCode(event.target.value)}
                                                    placeholder={t('aiAssistant.settings.oauthCodePlaceholder')}
                                                    size="small"
                                                    sx={fieldSx}
                                                    value={oauthCode}
                                                />
                                            </Box>
                                            <Button
                                                disabled={connecting}
                                                onClick={() => void handleCompleteOAuth()}
                                                size="small"
                                                sx={{ ...primaryButtonSx, alignSelf: 'flex-start' }}
                                                variant="contained"
                                            >
                                                {t('aiAssistant.settings.oauthComplete')}
                                            </Button>
                                        </>
                                    ) : null}
                                    {connectingMessage ? (
                                        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                                            <CircularProgress size={14} sx={{ color: palette.subtleText }} />
                                            <Typography sx={{ color: palette.subtleText, fontSize: 12.5 }}>
                                                {connectingMessage}
                                            </Typography>
                                        </Stack>
                                    ) : null}
                                    <Button
                                        onClick={handleCancelOAuth}
                                        size="small"
                                        sx={{ ...secondaryButtonSx, alignSelf: 'flex-start' }}
                                        variant="outlined"
                                    >
                                        {t('aiAssistant.settings.oauthCancel')}
                                    </Button>
                                </Stack>
                            </Box>
                        ) : null}
                    </>
                ) : null}
                {selectedMethod?.type === 'external' ? (
                    <>
                        {(selectedMethod.form ?? []).map((field) => renderFormField(field))}
                    </>
                ) : null}
                {selectedMethod?.type === 'command' ? (
                    <Box
                        sx={{
                            backgroundColor: palette.panelSoft,
                            border: `1px solid ${palette.border}`,
                            p: 1.5,
                        }}
                    >
                        <Typography sx={{ color: palette.subtleText, fontSize: 12.5 }}>
                            {t('aiAssistant.settings.commandHint')}
                        </Typography>
                        <Box
                            component="pre"
                            sx={{
                                color: palette.text,
                                fontFamily: 'monospace',
                                fontSize: 12,
                                m: 0,
                                mt: 0.75,
                                overflowX: 'auto',
                                whiteSpace: 'pre-wrap',
                            }}
                        >
                            {(selectedMethod.command ?? []).join(' ')}
                        </Box>
                        {commandStatus ? (
                            <Stack spacing={0.75} sx={{ mt: 1 }}>
                                {connectingMessage ? (
                                    <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                                        <CircularProgress size={14} sx={{ color: palette.subtleText }} />
                                        <Typography sx={{ color: palette.subtleText, fontSize: 12.5 }}>
                                            {connectingMessage}
                                        </Typography>
                                    </Stack>
                                ) : null}
                                <Button
                                    onClick={handleCancelCommand}
                                    size="small"
                                    sx={{ ...secondaryButtonSx, alignSelf: 'flex-start' }}
                                    variant="outlined"
                                >
                                    {t('aiAssistant.settings.oauthCancel')}
                                </Button>
                            </Stack>
                        ) : null}
                    </Box>
                ) : null}
                {!oauthAttempt && selectedMethod?.type !== 'command' ? (
                    <Box>
                        {renderFieldLabel(t('aiAssistant.settings.labelOptional'))}
                        <TextField
                            disabled={connecting}
                            fullWidth
                            onChange={(event) => setConnectionLabel(event.target.value)}
                            placeholder={t('aiAssistant.settings.labelPlaceholder')}
                            size="small"
                            sx={fieldSx}
                            value={connectionLabel}
                        />
                    </Box>
                ) : null}
                {connectError ? (
                    <Alert severity="error" variant="outlined" sx={noticeSx}>
                        {connectError}
                    </Alert>
                ) : null}
                {!oauthAttempt && selectedMethod?.type !== 'command' ? (
                    <Stack direction="row" spacing={1} sx={dialogFooterSx}>
                        <Button
                            disabled={connecting}
                            onClick={() => setSelectedIntegrationId(null)}
                            size="small"
                            sx={secondaryButtonSx}
                            variant="outlined"
                        >
                            {t('aiAssistant.settings.back')}
                        </Button>
                        <Button
                            disabled={connecting}
                            onClick={() => void handleConnect()}
                            size="small"
                            sx={primaryButtonSx}
                            variant="contained"
                        >
                            {connecting ? t('aiAssistant.settings.connecting') : t('aiAssistant.settings.connect')}
                        </Button>
                    </Stack>
                ) : null}
                {selectedMethod?.type === 'command' && !commandAttemptId ? (
                    <Stack direction="row" spacing={1} sx={dialogFooterSx}>
                        <Button
                            disabled={connecting}
                            onClick={() => setSelectedIntegrationId(null)}
                            size="small"
                            sx={secondaryButtonSx}
                            variant="outlined"
                        >
                            {t('aiAssistant.settings.back')}
                        </Button>
                        <Button
                            disabled={connecting}
                            onClick={() => void handleConnect()}
                            size="small"
                            sx={primaryButtonSx}
                            variant="contained"
                        >
                            {connecting ? t('aiAssistant.settings.connecting') : t('aiAssistant.settings.commandRun')}
                        </Button>
                    </Stack>
                ) : null}
            </Stack>
        )
    }

    return (
        <Stack spacing={2.25} sx={{ py: 1 }}>
            <Stack direction="row" spacing={2} sx={{ alignItems: 'flex-start', justifyContent: 'space-between' }}>
                <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ color: palette.text, fontSize: 14, fontWeight: 600 }}>
                        {t('aiAssistant.settings.modelsTitle')}
                    </Typography>
                    <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.6, mt: 0.5 }}>
                        {t('aiAssistant.settings.modelsHelper')}
                    </Typography>
                </Box>
                <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center', flexShrink: 0 }}>
                    <IconButton
                        aria-label={t('aiAssistant.settings.refreshProviders')}
                        disabled={integrationsQuery.isFetching || modelsQuery.isFetching}
                        onClick={() => {
                            void integrationsQuery.refetch()
                            void modelsQuery.refetch()
                        }}
                        size="small"
                        sx={{
                            border: `1px solid ${palette.border}`,
                            borderRadius: 0,
                            color: palette.subtleText,
                            height: 32,
                            width: 32,
                            '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                        }}
                    >
                        {integrationsQuery.isFetching || modelsQuery.isFetching ? (
                            <CircularProgress size={15} sx={{ color: palette.subtleText }} />
                        ) : (
                            <RefreshCw size={15} />
                        )}
                    </IconButton>
                    <Button
                        onClick={() => {
                            resetDialogState()
                            setDialogOpen(true)
                        }}
                        size="small"
                        startIcon={<Plus size={15} />}
                        sx={{ ...primaryButtonSx, whiteSpace: 'nowrap' }}
                        variant="contained"
                    >
                        {t('aiAssistant.settings.addModel')}
                    </Button>
                </Stack>
            </Stack>

            {integrationsQuery.isError || modelsQuery.isError ? (
                <Alert severity="warning" variant="outlined" sx={noticeSx}>
                    {t('aiAssistant.settings.unavailable')}
                </Alert>
            ) : (
                renderModelGroups()
            )}

            <SurfaceDialog
                aria-labelledby="ai-provider-dialog-title"
                contentStrategy="viewport-fixed"
                darkMode={colorMode === 'dark'}
                onClose={closeDialog}
                open={dialogOpen && dialogReady}
                paperSx={{
                    width: { xs: 'min(100%, 720px)', md: 'min(720px, calc(100% - 32px))' },
                    maxWidth: 720,
                }}
                scope="content"
                scopeRect={contentScopeRect}
                sx={dialogSx}
            >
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
                    {selectedIntegration ? (
                        <IconButton
                            aria-label={t('aiAssistant.settings.back')}
                            onClick={() => {
                                if (oauthAttempt && selectedIntegrationId) {
                                    void cancelAiIntegrationOAuth(selectedIntegrationId, oauthAttempt.attemptID).catch(
                                        () => undefined,
                                    )
                                }
                                resetDialogState()
                            }}
                            size="small"
                            sx={{
                                borderRadius: 0,
                                color: palette.subtleText,
                                height: 30,
                                width: 30,
                                '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                            }}
                        >
                            <ArrowLeft size={16} />
                        </IconButton>
                    ) : null}
                    <Typography
                        id="ai-provider-dialog-title"
                        sx={{ color: palette.text, flex: 1, fontSize: 16, fontWeight: 700 }}
                    >
                        {selectedIntegration
                            ? selectedIntegration.id === 'custom'
                                ? t('aiAssistant.settings.customProvider')
                                : selectedIntegration.name
                            : t('aiAssistant.settings.addModel')}
                    </Typography>
                    <IconButton
                        aria-label={t('aiAssistant.close')}
                        onClick={closeDialog}
                        size="small"
                        sx={{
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
                <Box sx={{ maxHeight: 'min(70vh, 600px)', overflowY: 'auto', px: 2.25, py: 2 }}>
                    {!selectedIntegration ? (
                        <Stack spacing={1.25}>
                            <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.6 }}>
                                {t('aiAssistant.settings.chooseProvider')}
                            </Typography>
                            <TextField
                                autoFocus
                                fullWidth
                                onChange={(event) => setSearch(event.target.value)}
                                placeholder={t('aiAssistant.settings.searchProvidersPlaceholder')}
                                size="small"
                                sx={fieldSx}
                                slotProps={{
                                    input: {
                                        startAdornment: (
                                            <Search
                                                size={15}
                                                style={{ color: palette.subtleText, marginRight: 8 }}
                                            />
                                        ),
                                    },
                                }}
                                value={search}
                            />
                            <Stack spacing={0}>
                                {catalogEntries.length === 0 ? (
                                    <Typography sx={{ color: palette.subtleText, fontSize: 13, py: 2 }}>
                                        {t('aiAssistant.settings.noProvidersFound')}
                                    </Typography>
                                ) : (
                                    catalogEntries.map((integration) => {
                                        const connectedCount = integration.connections.filter(
                                            (connection) => connection.type === 'credential',
                                        ).length
                                        return (
                                            <Button
                                                fullWidth
                                                key={integration.id}
                                                onClick={() => selectIntegration(integration)}
                                                sx={{
                                                    alignItems: 'center',
                                                    borderBottom: `1px solid ${palette.border}`,
                                                    borderRadius: 0,
                                                    color: palette.text,
                                                    display: 'flex',
                                                    justifyContent: 'space-between',
                                                    minHeight: 40,
                                                    px: 1,
                                                    textAlign: 'left',
                                                    textTransform: 'none',
                                                    '&:hover': { backgroundColor: palette.panelSoft },
                                                }}
                                            >
                                                <Box sx={{ alignItems: 'center', display: 'flex', gap: 1, minWidth: 0 }}>
                                                    <Typography noWrap sx={{ color: palette.text, fontSize: 13.5 }}>
                                                        {integration.id === 'custom'
                                                            ? t('aiAssistant.settings.customProvider')
                                                            : integration.name}
                                                    </Typography>
                                                    {connectedCount > 0 ? (
                                                        <Typography sx={{ color: palette.subtleText, fontSize: 11.5 }}>
                                                            {t('aiAssistant.settings.connected')}
                                                        </Typography>
                                                    ) : null}
                                                </Box>
                                                <ChevronRight size={15} style={{ color: palette.subtleText, flexShrink: 0 }} />
                                            </Button>
                                        )
                                    })
                                )}
                            </Stack>
                        </Stack>
                    ) : (
                        renderConnectBody()
                    )}
                </Box>
            </SurfaceDialog>

            <Menu
                anchorEl={providerMenu?.anchor ?? null}
                onClose={() => setProviderMenu(null)}
                open={Boolean(providerMenu)}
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
                            minWidth: 168,
                        },
                    },
                }}
            >
                {providerMenu && menuCanDelete ? (
                    <MenuItem
                        onClick={() => {
                            setDeleteProviderTarget({
                                providerId: providerMenu.providerId,
                                providerName: providerName(providerMenu.providerId),
                            })
                            setDeleteProviderError(null)
                            setProviderMenu(null)
                        }}
                        sx={menuDangerItemSx}
                    >
                        {t('aiAssistant.settings.deleteProvider')}
                    </MenuItem>
                ) : null}
            </Menu>

            <SurfaceDialog
                aria-labelledby="ai-delete-provider-dialog-title"
                contentStrategy="viewport-fixed"
                darkMode={colorMode === 'dark'}
                onClose={() => {
                    if (!deletingProvider) {
                        setDeleteProviderTarget(null)
                        setDeleteProviderError(null)
                    }
                }}
                open={Boolean(deleteProviderTarget) && dialogReady}
                paperSx={{ width: { xs: 'min(100%, 440px)', md: 'min(440px, calc(100% - 24px))' }, maxWidth: 440 }}
                scope="content"
                scopeRect={contentScopeRect}
                sx={dialogSx}
            >
                <Box sx={{ borderBottom: `1px solid ${palette.border}`, px: 2.25, py: 1.5 }}>
                    <Typography
                        id="ai-delete-provider-dialog-title"
                        sx={{ color: palette.text, fontSize: 16, fontWeight: 700 }}
                    >
                        {t('aiAssistant.settings.deleteProviderTitle')}
                    </Typography>
                </Box>
                <Box sx={{ borderBottom: `1px solid ${palette.border}`, px: 2.25, py: 2 }}>
                    <Typography sx={{ color: palette.subtleText, fontSize: 14, lineHeight: 1.7 }}>
                        {t('aiAssistant.settings.deleteProviderDescription', {
                            name: deleteProviderTarget?.providerName ?? '',
                        })}
                    </Typography>
                    {deleteProviderError ? (
                        <Alert severity="error" variant="outlined" sx={{ ...noticeSx, mt: 1.5 }}>
                            {deleteProviderError}
                        </Alert>
                    ) : null}
                </Box>
                <Stack direction="row" spacing={1} sx={{ justifyContent: 'flex-end', px: 2.25, py: 1.5 }}>
                    <Button
                        disabled={deletingProvider}
                        onClick={() => {
                            setDeleteProviderTarget(null)
                            setDeleteProviderError(null)
                        }}
                        size="small"
                        sx={secondaryButtonSx}
                        variant="outlined"
                    >
                        {t('aiAssistant.cancel')}
                    </Button>
                    <Button
                        disabled={deletingProvider}
                        onClick={() => void handleDeleteProvider()}
                        size="small"
                        sx={dangerButtonSx}
                        variant="contained"
                    >
                        {deletingProvider
                            ? t('aiAssistant.settings.deletingProvider')
                            : t('aiAssistant.settings.deleteProviderConfirm')}
                    </Button>
                </Stack>
            </SurfaceDialog>

            <SurfaceFeedbackToast
                darkMode={colorMode === 'dark'}
                message={feedback?.message ?? ''}
                onClose={() => setFeedback(null)}
                open={Boolean(feedback)}
                scope="content"
                scopeRect={contentScopeRect}
                severity={feedback?.severity ?? 'success'}
            />
        </Stack>
    )
}
