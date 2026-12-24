import {
    Alert,
    Avatar,
    Badge,
    Box,
    Button,
    Card,
    CardContent,
    Chip,
    CircularProgress,
    DialogActions,
    DialogContent,
    DialogTitle,
    IconButton,
    InputAdornment,
    Link,
    MenuItem,
    OutlinedInput,
    Stack,
    SvgIcon,
    TextField,
    Tooltip,
    Typography,
} from '@mui/material'
import { yaml as yamlLanguage } from '@codemirror/lang-yaml'
import { useQuery } from '@tanstack/react-query'
import CodeMirror from '@uiw/react-codemirror'
import { ChevronDown, Plug, Sparkles, Unplug } from 'lucide-react'
import { Link as RouterLink, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { PageHeaderActionButton, PageHeaderActionGroup } from '../../shared/design-system/page-header-actions'
import { PrewarmStatusChip, type PrewarmStatusState } from '../../shared/design-system/prewarm-status-chip'
import { PrewarmResumeDialog } from '../../shared/design-system/prewarm-resume-dialog'
import { SurfaceFeedbackToast, SurfaceNoticeAlert, SurfaceStateCard } from '../../shared/design-system/standard-surfaces'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { UnifiedAppCard } from '../../shared/design-system/unified-app-card'
import { resolveApiErrorMessage } from '../../shared/lib/api-error'
import { getContentScopeContainer, useContentScopeRect, type ContentScopeRect } from '../../shared/hooks/useContentScopeRect'
import { useAppColorMode } from '../../app/providers/color-mode'
import { AiAssistantDrawer } from '../ai/ai-assistant-drawer'
import {
    APP_STORE_SYNC_FAILURE_MESSAGE_KEYS,
    getAppStoreInstallDistributions,
    getAppStoreSyncFeedback,
    getDefaultAppStoreInstallVersion,
    getPreferredAppStoreInstallDistribution,
    getPreferredAppStoreScreenshot,
    getAppStoreVersionSummary,
    getServiceInstallPorts,
    matchesAppStoreSearch,
    resolveAppStoreNotice,
    type AppStoreCatalogItem,
    type AppStoreApp,
    type AppStoreDatabaseOption,
    type AppStoreServiceInstall,
} from './app-store-model'
import { checkPortAvailability, fetchPortSuggestions, isPortSettingKey, recommendPortForGroup, type PortCheckStatus, type PortProtocol, type PortSuggestion } from './app-store-ports'
import { checkDomains, domainRecommendationBase, domainRecommendationCandidates, firstAvailableDomain, type DomainCheckResult } from './domain-check'
import { DomainCheckIndicator } from './domain-check-indicator'
import { readAppStoreSessionState, writeAppStoreSessionState, type AppStoreSessionState } from './app-store-session-state'
import { useAppStoreApps } from './use-app-store-apps'
import { useAppStoreCatalogs } from './use-app-store-catalogs'
import { useMyApps, type MyApp } from '../my-apps/use-my-apps'

function formatRequirement(value: number | undefined) {
    return typeof value === 'number' ? value.toString() : '-'
}

function getAppInitial(value: string | undefined) {
    return (value ?? '?').trim().slice(0, 1).toUpperCase()
}

function getDefaultImagePath(locale: string) {
    return locale.toLowerCase().startsWith('zh') ? '/default.png' : '/default-en.png'
}

function getAppLogoSources(app: AppStoreApp, locale: string) {
    const sources = [app.logo?.imageurl, getDefaultImagePath(locale)]
    return sources.filter((value): value is string => Boolean(value))
}

function normalizeInstallName(value: string) {
    return value.toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 20)
}

function isInstallNameValid(value: string) {
    return /^[a-z][a-z0-9]{1,19}$/.test(value)
}

function normalizeCustomDomain(value: string) {
    return value.trim().toLowerCase()
}

/**
 * Why a hostname cannot be used at all. These are local rules only, so a malformed domain is
 * reported without asking the resolver; the key maps to `appStorePage.install.domainCheck.reason*`.
 */
function describeDomainFormatError(host: string): string | null {
    if (!host) return 'required'
    if (/^https?:\/\//i.test(host)) return 'reasonProtocol'
    if (/\s/.test(host)) return 'reasonSpace'
    if (host.includes('/')) return 'reasonPath'
    if (host.includes('@')) return 'reasonAt'
    if (/:\d+$/.test(host)) return 'reasonPort'
    if (host.length > 253) return 'reasonTooLong'
    if (!host.includes('.')) return 'reasonNeedDot'
    const labels = host.split('.')
    if (labels.some((label) => !/^[a-z0-9-]+$/i.test(label))) return 'reasonLabel'
    if (/^\d+$/.test(labels[labels.length - 1] ?? '')) return 'reasonNotDomain'
    return null
}

function DatabasePasswordVisibilityIcon({ visible }: { visible: boolean }) {
    return visible ? (
        <SvgIcon fontSize="small" viewBox="0 0 24 24">
            <path d="M12 7a5 5 0 0 1 5 5c0 .64-.13 1.26-.36 1.83l2.92 2.92c1.51-1.26 2.7-2.89 3.43-4.75-1.73-4.39-6-7.5-11-7.5-1.4 0-2.74.25-3.98.7l2.16 2.16C10.74 7.13 11.35 7 12 7zM2 4.27l2.28 2.28.46.46A11.8 11.8 0 0 0 1 12c1.73 4.39 6 7.5 11 7.5 1.55 0 3.03-.3 4.38-.84l.42.42L19.73 22 21 20.73 3.27 3 2 4.27zM7.53 9.8l1.55 1.55c-.05.21-.08.43-.08.65a3 3 0 0 0 3 3c.22 0 .44-.03.65-.08l1.55 1.55c-.67.33-1.41.53-2.2.53a5 5 0 0 1-5-5c0-.79.2-1.53.53-2.2zm4.31-.78 3.15 3.15.02-.16a3 3 0 0 0-3-3l-.17.01z" />
        </SvgIcon>
    ) : (
        <SvgIcon fontSize="small" viewBox="0 0 24 24">
            <path d="M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5c-1.73-4.39-6-7.5-11-7.5zm0 12.5a5 5 0 1 1 0-10 5 5 0 0 1 0 10zm0-8a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
        </SvgIcon>
    )
}

function PortCheckIcon({ status, size = 18 }: { status?: PortCheckStatus; size?: number }) {
    // Outline icons only: they sit next to the port switch and must read as one family.
    const outline = {
        fontSize: size,
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth: 1.8,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
    } as const

    if (status === 'available') {
        return (
            <SvgIcon sx={{ ...outline, color: 'success.main' }} viewBox="0 0 24 24">
                <path d="M5 13l4.5 4.5L19 7" />
            </SvgIcon>
        )
    }

    if (status === 'occupied' || status === 'invalid' || status === 'failed') {
        return (
            <SvgIcon sx={{ ...outline, color: 'error.main' }} viewBox="0 0 24 24">
                <circle cx="12" cy="12" r="9" />
                <path d="M12 8v5" />
                <path d="M12 16.4h.01" />
            </SvgIcon>
        )
    }

    return (
        <SvgIcon sx={{ ...outline, color: 'inherit' }} viewBox="0 0 24 24">
            <circle cx="10.5" cy="10.5" r="6" />
            <path d="M15.2 15.2 20 20" />
        </SvgIcon>
    )
}

function normalizeMountPath(value: string) {
    return value.trim().replace(/\\+/g, '/').replace(/^\.\//, '')
}

function isValidMountPath(value: string) {
    if (!value || value.startsWith('/') || value === '.' || value === '..') {
        return false
    }

    const parts = value.split('/')
    return parts.every((part) => Boolean(part) && part !== '.' && part !== '..')
}

function isValidCustomDomain(value: string) {
    if (!value || value.length > 253 || /\s/.test(value) || value.includes('://') || value.includes('/') || value.includes(':')) {
        return false
    }

    const labels = value.split('.')
    if (labels.length < 2) {
        return false
    }

    return labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label)) && !/^\d+$/.test(labels[labels.length - 1] ?? '')
}

function getInstallPortsValidationMessage(
    settings: Record<string, string>,
    t: (key: string, options?: Record<string, unknown>) => string,
    profile: string | null,
) {
    for (const [key, rawValue] of Object.entries(settings)) {
        if (!key.toLowerCase().includes('port') || (profile === 'external-db' && key === 'W9_DB_PORT_SET')) {
            continue
        }

        const value = rawValue.trim()
        const label = getInstallSettingLabel(key, t)
        if (!/^\d+$/.test(value)) {
            return { key, message: t('appStorePage.install.validation.port', { name: label }) }
        }

        const port = Number(value)
        if (!Number.isInteger(port) || port < 1 || port > 65535) {
            return { key, message: t('appStorePage.install.validation.port', { name: label }) }
        }
    }

    return null
}

type InstallFeedback = {
    severity: 'success' | 'error'
    message: string
}

type InstallFieldErrors = {
    appId?: string
    customDomain?: string
    registryAuth?: string
    settings?: Record<string, string | undefined>
    externalDatabases?: Record<string, string | undefined>
}

type ExternalDatabaseFormValue = {
    driver: string
    host: string
    port: string
    database: string
    user: string
    password: string
}

type ExternalDatabaseSelectionPayload = {
    driver: string
    host: string
    port: number
    database?: string
    user: string
    password: string
}

function defaultExternalDatabaseForm(option: AppStoreDatabaseOption): ExternalDatabaseFormValue {
    const driver = option.internal_driver ?? option.drivers?.[0]?.driver ?? ''
    const driverOption = option.drivers?.find((item) => item.driver === driver) ?? option.drivers?.[0]
    return {
        driver,
        host: '',
        port: driverOption?.default_port ? String(driverOption.default_port) : '',
        database: '',
        user: '',
        password: '',
    }
}

function externalDatabaseFormSignature(service: string, form: ExternalDatabaseFormValue) {
    return [service, form.driver, form.host.trim(), form.port.trim(), form.database.trim(), form.user.trim(), form.password]
        .join('\u0000')
}

type InstallError = Error & {
    statusCode?: number
    code?: string
}

type InstallTaskAcceptedResponse = {
    app_id: string
    tracking_id: string
    message: string
    details: string
}

type ImagePrewarmStatus = {
    ready: boolean
    missing: string[]
    task?: ImagePrewarmTask | null
}

type ImagePrewarmTask = {
    task_id: string
    queue_state: 'queued' | 'running' | 'success' | 'failed' | 'cancelled'
}

/** The chip label keys reuse the existing prewarm copy instead of duplicating the same wording. */
const PREWARM_LABEL_KEYS: Record<PrewarmStatusState, string> = {
    idle: 'action',
    success: 'ready',
    running: 'running',
    queued: 'queued',
    failed: 'failed',
    cancelled: 'cancelled',
}

type ProductAuthFavoritesResponse = {
    favorites: string[]
}

type AppStoreSyncStatusResponse = {
    status: 'running' | 'idle'
    lastSyncedAt?: string
    datasetVersion?: string
}

type AppStoreStateResponse = {
    assetsStatus?: 'ready' | 'updating' | 'unavailable'
    syncStatus?: 'ready' | 'incompatible' | 'failed'
    incompatibility?: { message?: string; upgradeRequired?: boolean } | null
    lastSyncError?: string | null
    lastSyncErrorCode?: string | null
    channel?: string
    datasetVersion?: string
    catalogDatasetVersion?: string
    libraryDatasetVersion?: string
    generatedAt?: string
    lastSyncedAt?: string
    syncMode?: string
    updated?: boolean
    snapshotRoot?: string
}

type ComposeEnvironmentRow = {
    id: string
    key: string
    value: string
}

type ComposeMountRow = {
    id: string
    path: string
    content: string
}

// Port fields stay blank until the platform suggests ports. Waiting is usually instant, so the
// spinner is delayed to avoid flicker, and the request is bounded so a stalled network still falls
// back to the template values instead of leaving the fields empty forever.
const PORT_SUGGESTION_TIMEOUT_MS = 8_000
const PORT_SUGGESTION_SPINNER_DELAY_MS = 250

const DEFAULT_COMPOSE_TEMPLATE = `services:
  nginx:
    image: nginx:latest
    ports:
      - "8080:80"
    environment:
      - WELCOME_MSG=Hello Websoft9
    volumes:
      - ./html:/usr/share/nginx/html

networks:
  default:
    name: $W9_NETWORK
    external: true
`

async function requestJson<T>(input: string, init?: RequestInit): Promise<T> {
    const response = await fetch(input, {
        credentials: 'include',
        headers: {
            'Content-Type': 'application/json',
            ...(init?.headers ?? {}),
        },
        ...init,
    })

    const payload = (await response.json().catch(() => null)) as { details?: string; message?: string } | T | null
    if (!response.ok) {
        const body = payload && typeof payload === 'object' ? (payload as { details?: string; message?: string }) : null
        const code = typeof body?.message === 'string' ? body.message : ''
        const details = typeof body?.details === 'string' && body.details ? body.details : ''
        // The backend answers in English; the code lets a caller show its own localized copy.
        const error = new Error(details || code || `HTTP ${response.status}`) as Error & { code?: string; status?: number }
        error.code = code
        error.status = response.status
        throw error
    }

    return payload as T
}

async function fetchFavorites() {
    return requestJson<ProductAuthFavoritesResponse>('/api/auth/favorites', { method: 'GET' })
}

function formatFullSyncTimestamp(value: string | undefined, locale: string) {
    if (!value) {
        return null
    }

    const timestamp = new Date(value)
    if (Number.isNaN(timestamp.getTime())) {
        return null
    }

    return new Intl.DateTimeFormat(locale, {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false,
    }).format(timestamp)
}

async function installComposeApp(payload: {
    app_id: string
    compose_content: string
    env: Array<{ key: string; value: string }>
    mounts: Array<{ path: string; content: string }>
    domain?: string
}) {
    return requestJson<InstallTaskAcceptedResponse>('/api/apps/install/compose', {
        method: 'POST',
        body: JSON.stringify(payload),
    })
}

/** One declared access group of an Access V2 template, as the install API accepts it. */
type InstallPortGroup = {
    id: string
    public: boolean
    mapped_port: number | null
    domains: string[]
    primary_domain: string | null
}

async function installApp(
    app: AppStoreApp,
    appId: string,
    dist: string,
    version: string,
    serviceInstall: AppStoreServiceInstall | null | undefined,
    settings: Record<string, string>,
    domainNames: string[],
    proxyEnabled: boolean,
    profile: string | null,
    portGroups: InstallPortGroup[] | null,
    registryAuth: { username: string; password: string } | null = null,
    externalDatabases: Record<string, ExternalDatabaseSelectionPayload> | null = null,
) {
    const installPorts = getServiceInstallPorts(serviceInstall)
    const requestSettings = serviceInstall
        ? {
            ...(profile === 'external-db' ? Object.fromEntries(Object.entries(settings).filter(([key]) =>
                ['W9_DB_HOST_SET', 'W9_DB_PORT_SET', 'W9_DB_NAME_SET', 'W9_DB_USER_SET', 'W9_DB_PASSWORD_SET'].includes(key),
            )) : {}), ...Object.fromEntries((portGroups ?? []).flatMap(({ id, mapped_port }) => {
                const setting = installPorts?.find((group) => group.id === id)?.port_setting
                return setting && mapped_port != null ? [[setting, String(mapped_port)]] : []
            }))
        }
        : settings
    const response = await fetch(app.app_origin === 'local' ? '/api/apps/local/install' : '/api/apps/install', {
        method: 'POST',
        credentials: 'include',
        headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            app_name: app.key,
            edition: {
                dist,
                version,
            },
            app_id: appId,
            proxy_enabled: proxyEnabled,
            domain_names: domainNames,
            settings: requestSettings,
            ...(serviceInstall?.declared ? { port_groups: portGroups, direct_host: window.location.hostname, package_revision: app.package_revision } : {}),
            ...(profile ? { profile } : {}),
            ...(externalDatabases ? { external_databases: externalDatabases } : {}),
            ...(registryAuth ? { registry_auth: registryAuth } : {}),
        }),
    })

    if (!response.ok) {
        let detail = `Failed to install app: ${response.status}`

        let code: string | undefined
        try {
            const body = (await response.json()) as { details?: string; message?: string; code?: string }
            detail = resolveApiErrorMessage(body, detail)
            code = body.code
        } catch {
            // Ignore response parsing failures and fall back to status text.
        }

        const error = new Error(detail) as InstallError
        error.statusCode = response.status
        error.code = code
        throw error
    }

    return response.json().catch(() => null) as Promise<InstallTaskAcceptedResponse | null>
}

async function testExternalDatabaseConnection(app: AppStoreApp, version: string, profile: string, settings: Record<string, string>) {
    return requestJson<{ status: string; database_type: string }>('/api/apps/install/external-db/test-connection', {
        method: 'POST',
        body: JSON.stringify({
            app_name: app.key,
            ...(app.app_origin === 'local' ? { app_origin: 'local' } : {}),
            app_version: version,
            profile,
            host: settings.W9_DB_HOST_SET,
            port: Number(settings.W9_DB_PORT_SET),
            ...(settings.W9_DB_NAME_SET ? { database_name: settings.W9_DB_NAME_SET } : {}),
            username: settings.W9_DB_USER_SET,
            password: settings.W9_DB_PASSWORD_SET,
        }),
    })
}

async function testV3ExternalDatabaseConnection(
    app: AppStoreApp,
    version: string,
    service: string,
    form: ExternalDatabaseFormValue,
) {
    const database = form.database.trim()
    return requestJson<{ status: string; database_type: string }>('/api/apps/install/external-db/test-connection', {
        method: 'POST',
        body: JSON.stringify({
            app_name: app.key,
            ...(app.app_origin === 'local' ? { app_origin: 'local' } : {}),
            app_version: version,
            service,
            driver: form.driver,
            host: form.host.trim(),
            port: Number(form.port.trim()),
            ...(database ? { database } : {}),
            username: form.user.trim(),
            password: form.password,
        }),
    })
}

function AppLogo({ app, locale }: { app: AppStoreApp; locale: string }) {
    const containerRef = useRef<HTMLDivElement | null>(null)
    const [sourceIndex, setSourceIndex] = useState(0)
    const [shouldLoadImage, setShouldLoadImage] = useState(false)
    const label = app.trademark ?? app.key
    const sources = getAppLogoSources(app, locale)

    useEffect(() => {
        setSourceIndex(0)
        setShouldLoadImage(false)
    }, [app.key, app.logo?.imageurl, locale])

    useEffect(() => {
        const node = containerRef.current
        if (!node) {
            return
        }

        if (typeof IntersectionObserver === 'undefined') {
            setShouldLoadImage(true)
            return
        }

        const observer = new IntersectionObserver(
            (entries) => {
                if (entries.some((entry) => entry.isIntersecting || entry.intersectionRatio > 0)) {
                    setShouldLoadImage(true)
                    observer.disconnect()
                }
            },
            {
                rootMargin: '240px 0px',
            },
        )

        observer.observe(node)

        return () => {
            observer.disconnect()
        }
    }, [app.key, app.logo?.imageurl, locale])

    return (
        <Box
            ref={containerRef}
            sx={{
                width: '100%',
                height: '100%',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
            }}
        >
            {!shouldLoadImage || sources.length === 0 || sourceIndex >= sources.length ? (
                <Avatar
                    variant="rounded"
                    sx={{
                        width: '100%',
                        height: '100%',
                        borderRadius: '4px',
                        background: 'var(--ds-color-surface-soft)',
                        color: 'var(--ds-color-text-strong)',
                        fontSize: 28,
                        fontWeight: 600,
                        border: '1px solid var(--ds-color-border)',
                    }}
                >
                    {getAppInitial(label)}
                </Avatar>
            ) : (
                <Box
                    component="img"
                    alt={label ?? 'App'}
                    src={sources[sourceIndex]}
                    loading="lazy"
                    decoding="async"
                    referrerPolicy="no-referrer"
                    onError={() => {
                        setSourceIndex((currentValue) => currentValue + 1)
                    }}
                    sx={{
                        width: '100%',
                        height: '100%',
                        objectFit: 'contain',
                        borderRadius: '4px',
                        backgroundColor: 'transparent',
                        p: 0,
                    }}
                />
            )}
        </Box>
    )
}

function AppScreenshot({ app, alt }: { app: AppStoreApp; alt: string }) {
    const screenshot = getPreferredAppStoreScreenshot(app)
    const [failed, setFailed] = useState(false)

    useEffect(() => {
        setFailed(false)
    }, [app.key, screenshot])

    // Apps without a screenshot used to fall back to a placeholder graphic, which read as a broken
    // preview and pushed the real content down. Hide the hero area entirely instead.
    if (!screenshot || failed) {
        return null
    }

    return (
        <Box
            sx={{
                width: 'calc(100% - 16px)',
                maxWidth: 680,
                height: { xs: 240, md: 360 },
                display: 'flex',
                alignItems: 'stretch',
                justifyContent: 'center',
                mx: 'auto',
                mt: 1,
                mb: 1.75,
                overflow: 'hidden',
                backgroundColor: '#fff',
            }}
        >
            <Box
                component="img"
                alt={alt}
                src={screenshot}
                referrerPolicy="no-referrer"
                onError={() => {
                    setFailed(true)
                }}
                sx={{
                    width: '100%',
                    height: '100%',
                    display: 'block',
                    objectFit: 'cover',
                    objectPosition: 'top center',
                    backgroundColor: '#fff',
                }}
            />
        </Box>
    )
}

function GitHubMarkIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M12 2C6.48 2 2 6.59 2 12.25c0 4.52 2.87 8.35 6.84 9.7.5.1.66-.22.66-.49 0-.24-.01-1.03-.01-1.86-2.78.62-3.37-1.22-3.37-1.22-.46-1.2-1.11-1.52-1.11-1.52-.91-.64.07-.63.07-.63 1 .07 1.53 1.06 1.53 1.06.9 1.57 2.35 1.12 2.92.85.09-.67.35-1.12.63-1.38-2.22-.26-4.56-1.15-4.56-5.13 0-1.13.39-2.05 1.03-2.77-.1-.26-.45-1.32.1-2.75 0 0 .84-.28 2.75 1.06A9.3 9.3 0 0 1 12 6.84c.85 0 1.71.12 2.51.36 1.91-1.34 2.75-1.06 2.75-1.06.55 1.43.2 2.49.1 2.75.64.72 1.03 1.64 1.03 2.77 0 3.99-2.35 4.87-4.58 5.12.36.32.69.95.69 1.92 0 1.39-.01 2.5-.01 2.84 0 .27.17.59.67.49A10.1 10.1 0 0 0 22 12.25C22 6.59 17.52 2 12 2Z" />
        </SvgIcon>
    )
}

function DocumentationIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M6 3.75A2.25 2.25 0 0 0 3.75 6v12A2.25 2.25 0 0 0 6 20.25h12A2.25 2.25 0 0 0 20.25 18V8.56a2.25 2.25 0 0 0-.66-1.59l-2.56-2.56a2.25 2.25 0 0 0-1.59-.66H6Zm8.25 1.7 3.3 3.3h-3.3v-3.3ZM8.25 11.25h7.5v1.5h-7.5v-1.5Zm0 3h7.5v1.5h-7.5v-1.5Zm0-6h3.75v1.5H8.25v-1.5Z" />
        </SvgIcon>
    )
}

function WebsiteIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm6.93 9h-3.12a15.7 15.7 0 0 0-1.1-4.12A8.03 8.03 0 0 1 18.93 11ZM12 4c.82 1.18 1.49 2.74 1.76 4.5h-3.52C10.51 6.74 11.18 5.18 12 4ZM4.26 13h3.93c.08 1.66.37 3.22.82 4.5A8.04 8.04 0 0 1 4.26 13Zm0-2a8.04 8.04 0 0 1 4.75-4.5A15.7 15.7 0 0 0 8.19 11H4.26Zm5.95 0c.08-1.61.35-3.12.79-4.38C11.31 5.7 11.65 4.94 12 4.4c.35.54.69 1.3 1 2.22.44 1.26.71 2.77.79 4.38h-3.58Zm0 2h3.58c-.08 1.61-.35 3.12-.79 4.38-.31.92-.65 1.68-1 2.22-.35-.54-.69-1.3-1-2.22-.44-1.26-.71-2.77-.79-4.38Zm4.5 4.5c.45-1.28.74-2.84.82-4.5h3.93a8.04 8.04 0 0 1-4.75 4.5Z" />
        </SvgIcon>
    )
}

function RefreshIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M17.65 6.35A7.95 7.95 0 0 0 12 4a8 8 0 1 0 7.75 10h-2.08A6 6 0 1 1 12 6c1.3 0 2.5.42 3.47 1.13L13 10h7V3l-2.35 3.35Z" />
        </SvgIcon>
    )
}

function CloseIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M18.3 5.71 12 12l6.3 6.29-1.42 1.42L10.59 13.4 4.29 19.7l-1.41-1.42L9.17 12 2.88 5.71 4.29 4.29l6.3 6.3 6.29-6.3 1.42 1.42Z" />
        </SvgIcon>
    )
}

function FavoriteIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="m12 21.35-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09A5.96 5.96 0 0 1 16.5 3C19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35Z" />
        </SvgIcon>
    )
}

function StarIcon({ filled }: { filled: boolean }) {
    return (
        <SvgIcon viewBox="0 0 24 24">
            {filled
                ? <path d="M12 17.27 18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z" />
                : <path d="m22 9.24-7.19-.62L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21 12 17.27 18.18 21l-1.63-7.03L22 9.24zM12 15.4l-3.76 2.27 1-4.28-3.32-2.88 4.38-.38L12 6.1l1.71 4.04 4.38.38-3.32 2.88 1 4.28L12 15.4z" />}
        </SvgIcon>
    )
}

function SyncIcon() {
    return (
        <SvgIcon viewBox="0 0 24 24">
            <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z" />
        </SvgIcon>
    )
}

function getDocumentationUrl(app: AppStoreApp, resolvedLanguage: string) {
    const localePrefix = resolvedLanguage.toLowerCase().startsWith('zh') ? '' : 'en/'
    return `https://support.websoft9.com/${localePrefix}docs/${app.key ?? ''}`
}

function getGitHubUrl(app: AppStoreApp) {
    return `https://github.com/Websoft9/docker-library/tree/main/apps/${app.key ?? ''}`
}

function getWebsiteUrl(app: AppStoreApp) {
    return app.websiteurl?.trim() || null
}

// App update times come from the published library index; older datasets omit the field entirely.
function formatAppStoreUpdatedAt(value: string | undefined, locale: string) {
    const rawValue = (value ?? '').trim()
    if (!rawValue) {
        return ''
    }

    const parsed = new Date(rawValue)
    if (Number.isNaN(parsed.getTime())) {
        return ''
    }

    return new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }).format(parsed)
}

const knownInstallSettingLabelKeys: Record<string, string> = {
    W9_HTTP_PORT_SET: 'appStorePage.install.httpPortLabel',
    W9_HTTPS_PORT_SET: 'appStorePage.install.httpsPortLabel',
    W9_DB_PORT_SET: 'appStorePage.install.databasePortLabel',
}

function humanizeInstallSettingToken(token: string) {
    return token
        .toLowerCase()
        .replace(/(^|\s)(\w)/g, (value) => value.toUpperCase())
}

function formatInstallSettingName(value: string, t: (key: string, options?: Record<string, unknown>) => string) {
    return value
        .split('_')
        .filter(Boolean)
        .map((token) => {
            const translationKey = `appStorePage.install.settingTokens.${token.toUpperCase()}`
            const label = t(translationKey, { defaultValue: '' })
            return label && label !== translationKey ? label : humanizeInstallSettingToken(token)
        })
        .join(' ')
}

function getInstallSettingLabel(key: string, t: (key: string, options?: Record<string, unknown>) => string) {
    const knownLabelKey = knownInstallSettingLabelKeys[key]
    if (knownLabelKey) {
        return t(knownLabelKey)
    }

    const normalizedKey = key.replace(/^W9_/, '').replace(/_SET$/, '')
    if (!normalizedKey) {
        return key
    }

    if (normalizedKey.endsWith('_PORT')) {
        const portName = normalizedKey.slice(0, -'_PORT'.length)
        return t('appStorePage.install.dynamicPortLabel', {
            name: formatInstallSettingName(portName, t),
        })
    }

    return t('appStorePage.install.dynamicSettingLabel', {
        name: formatInstallSettingName(normalizedKey, t),
    })
}


type DomainSettingsResponse = {
    wildcard_domain?: string | null
}

type CatalogOption = {
    key: string
    title: string
    count: number
}

type DetailDialogSource = 'catalog' | 'favorites'
type InstallSourceKey = 'marketplace' | 'compose'

type AppStorePageProps = {
    lockedInstallSource?: InstallSourceKey
    hideInstallSourceSelector?: boolean
}

type AppStoreScopedOverlayProps = {
    open: boolean
    scopeRect: ContentScopeRect | null
    onClose: () => void
    maxWidth?: number
    preferredHeight?: number
    verticalPlacement?: 'center' | 'top'
    children: ReactNode
}

function AppStoreScopedOverlay({ open, scopeRect, onClose, maxWidth = 800, preferredHeight, verticalPlacement = 'center', children, darkMode = false }: AppStoreScopedOverlayProps & { darkMode?: boolean }) {
    const palette = getSurfacePalette(darkMode)

    useEffect(() => {
        if (!open) {
            return
        }

        const handleKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                onClose()
            }
        }

        window.addEventListener('keydown', handleKeyDown)
        return () => {
            window.removeEventListener('keydown', handleKeyDown)
        }
    }, [onClose, open])

    if (!open || !scopeRect || typeof document === 'undefined') {
        return null
    }

    const verticalPadding = verticalPlacement === 'top' ? 20 : 32
    const availableHeight = Math.max(Math.round(scopeRect.height) - verticalPadding, 240)
    const resolvedHeight = preferredHeight ? Math.min(availableHeight, preferredHeight) : null

    return createPortal(
        <Box
            sx={{
                position: 'fixed',
                top: scopeRect.top,
                left: scopeRect.left,
                width: scopeRect.width,
                height: scopeRect.height,
                zIndex: 1400,
            }}
        >
            <Box
                onClick={onClose}
                sx={{
                    position: 'absolute',
                    inset: 0,
                    backgroundColor: palette.overlay,
                }}
            />
            <Box
                sx={{
                    position: 'absolute',
                    inset: 0,
                    display: 'flex',
                    alignItems: verticalPlacement === 'top' ? 'flex-start' : 'center',
                    justifyContent: 'center',
                    px: { xs: 1.5, md: 1.5 },
                    py: verticalPlacement === 'top' ? { xs: 1.5, md: 2 } : { xs: 1.5, md: 2.5 },
                    pointerEvents: 'none',
                }}
            >
                <Box
                    role="dialog"
                    aria-modal="true"
                    onClick={(event) => {
                        event.stopPropagation()
                    }}
                    sx={{
                        pointerEvents: 'auto',
                        width: { xs: 'min(100%, 800px)', md: `min(${maxWidth}px, calc(100% - 16px))` },
                        maxWidth: `${maxWidth}px`,
                        height: resolvedHeight ? `${resolvedHeight}px` : 'auto',
                        maxHeight: `${availableHeight}px`,
                        display: 'flex',
                        flexDirection: 'column',
                        backgroundColor: palette.dialogBg,
                        color: palette.text,
                        borderRadius: '2px',
                        boxShadow: darkMode ? '0 24px 64px rgba(2, 6, 23, 0.62)' : '0 16px 40px rgba(15, 23, 42, 0.16)',
                        border: `1px solid ${palette.borderStrong}`,
                        overflow: 'hidden',
                    }}
                >
                    {children}
                </Box>
            </Box>
        </Box>,
        document.body,
    )
}

function formatCatalogOptionLabel(category: CatalogOption, options?: { hideCount?: boolean }) {
    if (options?.hideCount) {
        return category.title
    }

    return `${category.title}(${category.count})`
}

function getAppStoreCardKey(app: AppStoreApp) {
    return `${app.app_origin ?? 'official'}-${app.key ?? app.trademark ?? 'app'}`
}

function getSubCatalogs(catalogs: AppStoreCatalogItem[], selectedMainCatalogKey: string) {
    if (selectedMainCatalogKey === 'all') {
        return []
    }

    const selectedMain = catalogs.find((catalog) => catalog.key === selectedMainCatalogKey)
    const subCatalogs = selectedMain?.linkedFrom?.catalogCollection?.items ?? []

    return [...subCatalogs].sort((left, right) => {
        if (left.position == null && right.position == null) {
            return 0
        }

        if (left.position == null) {
            return 1
        }

        if (right.position == null) {
            return -1
        }

        return left.position - right.position
    })
}

function matchesLegacyMainCatalog(app: AppStoreApp, selectedMainCatalogKey: string) {
    if (selectedMainCatalogKey === 'all') {
        return true
    }

    return (app.catalogCollection?.items ?? []).some((mainCategory) =>
        (mainCategory.catalogCollection?.items ?? []).some((subCategory) => subCategory.key === selectedMainCatalogKey),
    )
}

function matchesLegacySubCatalog(app: AppStoreApp, selectedSubCatalogKey: string) {
    if (selectedSubCatalogKey === 'all') {
        return true
    }

    return (app.catalogCollection?.items ?? []).some((mainCategory) => mainCategory.key === selectedSubCatalogKey)
}

export function AppStorePage({ lockedInstallSource, hideInstallSourceSelector = false }: AppStorePageProps) {
    const { t, i18n } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const location = useLocation()
    const navigate = useNavigate()
    const [searchParams, setSearchParams] = useSearchParams()
    const [searchValue, setSearchValue] = useState(() => searchParams.get('keyword') ?? '')
    const [aiDrawerOpen, setAiDrawerOpen] = useState(false)
    const [selectedMainCatalogKey, setSelectedMainCatalogKey] = useState('all')
    const [selectedSubCatalogKey, setSelectedSubCatalogKey] = useState('all')
    const [selectedApp, setSelectedApp] = useState<AppStoreApp | null>(null)
    const [isInstallMode, setIsInstallMode] = useState(false)
    const [installStep, setInstallStep] = useState(0)
    const [showOtherServices, setShowOtherServices] = useState(false)
    const installAccessGrid = 'minmax(112px, .85fr) minmax(260px, 1.65fr) minmax(200px, 2fr)'
    const [installSeedAppKey, setInstallSeedAppKey] = useState<string | null>(null)
    // The page unmounts on navigation, so the surface the operator left behind is kept outside the
    // component and read back on mount.
    const appStoreSessionRef = useRef<AppStoreSessionState | null>(readAppStoreSessionState())
    const sessionSettledRef = useRef(false)
    const skipInstallSeedRef = useRef(false)
    const [installName, setInstallName] = useState(() => appStoreSessionRef.current?.installName ?? '')
    const [selectedDist, setSelectedDist] = useState(() => appStoreSessionRef.current?.selectedDist ?? '')
    const [selectedVersion, setSelectedVersion] = useState(() => appStoreSessionRef.current?.selectedVersion ?? '')
    const installDistributions = selectedApp ? getAppStoreInstallDistributions(selectedApp) : []
    const selectedServiceInstall = selectedApp?.service_install_versions
        ? selectedApp.service_install_versions[selectedDist]?.[selectedVersion]
        : selectedApp?.service_install
    const selectedPorts = useMemo(() => getServiceInstallPorts(selectedServiceInstall), [selectedServiceInstall])
    const requiresImageAuth = Boolean(selectedServiceInstall?.requires_image_auth)
    const imageAuthRegistry = selectedServiceInstall?.image_auth_registry ?? ''
    const serviceInstallErrorCode = selectedApp?.service_install_versions
        ? selectedApp.service_install_errors?.[selectedDist]?.[selectedVersion]
        ?? (selectedServiceInstall ? null : 'unsupported_package')
        : null
    const serviceInstallErrorMessage = serviceInstallErrorCode
        ? t('appStorePage.install.serviceInstallError.unsupported_package')
        : null
    const [registryUsername, setRegistryUsername] = useState('')
    const [registryPassword, setRegistryPassword] = useState('')
    const [isRegistryPasswordVisible, setIsRegistryPasswordVisible] = useState(false)
    const [installSettings, setInstallSettings] = useState<Record<string, string>>(() => appStoreSessionRef.current?.installSettings ?? {})
    const [portCheckStates, setPortCheckStates] = useState<Record<string, PortCheckStatus>>({})
    const portInputRefs = useRef<Record<string, HTMLInputElement | null>>({})
    const [portRangeExhausted, setPortRangeExhausted] = useState(false)
    const [showPortSuggestionSpinner, setShowPortSuggestionSpinner] = useState(false)
    const [isPortSuggestionPending, setIsPortSuggestionPending] = useState(false)
    // Access-table ports arrive from the platform range a moment after a row opens. Until that
    // answer lands the field is legitimately empty, so it must not flash an error state.
    const [accessPortPending, setAccessPortPending] = useState<Record<string, boolean>>({})
    // Empty ports and hosts are only an error once the operator tried to install.
    const [installSubmitAttempted, setInstallSubmitAttempted] = useState(false)
    const [selectedInstallProfile, setSelectedInstallProfile] = useState<string | null>(() => appStoreSessionRef.current?.selectedInstallProfile ?? null)
    const [profileInstallSettings, setProfileInstallSettings] = useState<Record<string, Record<string, string>>>(() => appStoreSessionRef.current?.profileInstallSettings ?? {})
    const [isTestingDatabase, setIsTestingDatabase] = useState(false)
    const [isDatabasePasswordVisible, setIsDatabasePasswordVisible] = useState(false)
    const [installError, setInstallError] = useState<string | null>(null)
    // Hostname resolution is advisory: it never blocks an install on its own, only on `conflict`.
    const [domainCheck, setDomainCheck] = useState<DomainCheckResult>({})
    const [domainCheckBusy, setDomainCheckBusy] = useState<string[]>([])
    const [domainWarningDomains, setDomainWarningDomains] = useState<Array<{ domain: string; status: string }> | null>(null)
    const domainWarningAcceptedRef = useRef(false)
    const [installToastRevision, setInstallToastRevision] = useState(0)
    const [installFieldErrors, setInstallFieldErrors] = useState<InstallFieldErrors>({})
    const [installFeedback, setInstallFeedback] = useState<InstallFeedback | null>(null)
    const [testedDatabaseConnectionSignature, setTestedDatabaseConnectionSignature] = useState<string | null>(null)
    const [externalDatabaseModes, setExternalDatabaseModes] = useState<Record<string, 'internal' | 'external'>>({})
    const [externalDatabaseForms, setExternalDatabaseForms] = useState<Record<string, ExternalDatabaseFormValue>>({})
    const [externalDatabaseTestingService, setExternalDatabaseTestingService] = useState<string | null>(null)
    const [testedExternalDatabaseSignatures, setTestedExternalDatabaseSignatures] = useState<Record<string, string>>({})
    const [isSubmittingInstall, setIsSubmittingInstall] = useState(false)
    const [isSubmittingPrewarm, setIsSubmittingPrewarm] = useState(false)
    const [installConfirmOpen, setInstallConfirmOpen] = useState(false)
    const [prewarmResumeOpen, setPrewarmResumeOpen] = useState(false)
    const [prewarmStatus, setPrewarmStatus] = useState<ImagePrewarmStatus | null>(null)
    const [imageCheck, setImageCheck] = useState<{ key: string; state: 'ready' | 'failed' } | null>(null)
    const [imageCheckRevision, setImageCheckRevision] = useState(0)
    const [showInstallPreparation, setShowInstallPreparation] = useState(false)
    const [prewarmQueueState, setPrewarmQueueState] = useState<ImagePrewarmTask['queue_state'] | null>(null)
    const [isRefreshingStore, setIsRefreshingStore] = useState(false)
    const [isLocalRefreshing, setIsLocalRefreshing] = useState(false)
    const [refreshConfirmOpen, setRefreshConfirmOpen] = useState(false)
    const [refreshFeedback, setRefreshFeedback] = useState<{ severity: 'success' | 'error'; message: string } | null>(null)
    const [wildcardDomain, setWildcardDomain] = useState(() => appStoreSessionRef.current?.wildcardDomain ?? '')
    const [domainSettingsPending, setDomainSettingsPending] = useState(true)
    const [isDomainEnabled, setIsDomainEnabled] = useState(() => appStoreSessionRef.current?.isDomainEnabled ?? true)
    const MAX_CUSTOM_DOMAINS = 5
    const [customDomains, setCustomDomains] = useState<string[]>(() => appStoreSessionRef.current?.customDomains ?? [])
    // Domains belong to a single access group: adding one for Kong's gateway must never add it to
    // the admin row as well.
    const [serviceDomains, setServiceDomains] = useState<Record<string, { open: boolean; port: string; platformHost: string | null; customs: string[] }>>({})
    // Async port suggestions need the freshest table without re-running their closures.
    const serviceDomainsRef = useRef(serviceDomains)
    serviceDomainsRef.current = serviceDomains
    // A port the platform picked may turn out to be busy; remembering it lets us swap it out
    // without ever overwriting a value the operator typed.
    const autoSuggestedPortsRef = useRef<Record<string, string>>({})
    // Every hostname the access step currently shows, so one resolver round covers the whole table.
    const domainCheckTargets = useMemo(() => {
        const hosts = new Set<string>()
        for (const entry of Object.values(serviceDomains)) {
            const platformHost = normalizeCustomDomain(entry.platformHost ?? '')
            if (platformHost) hosts.add(platformHost)
            for (const raw of entry.customs) {
                const host = normalizeCustomDomain(raw)
                if (host) hosts.add(host)
            }
        }
        return [...hosts]
    }, [serviceDomains])
    const domainExpectedHost = typeof window !== 'undefined' ? window.location.hostname : ''
    const [composeAppId, setComposeAppId] = useState('customapp')
    const [composeDomain, setComposeDomain] = useState('')
    const [composeContent, setComposeContent] = useState(DEFAULT_COMPOSE_TEMPLATE)
    const [composeEnvRows, setComposeEnvRows] = useState<ComposeEnvironmentRow[]>([{ id: 'env-1', key: '', value: '' }])
    const [composeMountRows, setComposeMountRows] = useState<ComposeMountRow[]>([{ id: 'mount-1', path: '', content: '' }])
    const [selectedComposeMountId, setSelectedComposeMountId] = useState('mount-1')
    const [composeEnvExpanded, setComposeEnvExpanded] = useState(false)
    const [composeMountExpanded, setComposeMountExpanded] = useState(false)
    const [composeFieldErrors, setComposeFieldErrors] = useState<{ appId?: string; composeContent?: string; domain?: string; env?: string; mountPath?: string }>({})
    const [isSubmittingCompose, setIsSubmittingCompose] = useState(false)
    const [isFavoritesOpen, setIsFavoritesOpen] = useState(false)
    const [detailDialogSource, setDetailDialogSource] = useState<DetailDialogSource>('catalog')
    const previousSyncStatusRef = useRef<AppStoreSyncStatusResponse['status'] | null>(null)
    const appIdInputRef = useRef<HTMLInputElement | null>(null)
    const composeFileInputRef = useRef<HTMLInputElement | null>(null)
    const composeEnvFileInputRef = useRef<HTMLInputElement | null>(null)
    const composeMountFileInputRef = useRef<HTMLInputElement | null>(null)
    const installSettingInputRefs = useRef<Record<string, HTMLInputElement | null>>({})
    const portSuggestionCacheRef = useRef<Record<string, PortSuggestion[]>>({})
    const portSuggestionSpinnerTimerRef = useRef<number | null>(null)
    const lastInstallSeverityRef = useRef<'error' | 'success'>('error')
    const lastRefreshSeverityRef = useRef<'success' | 'error'>('success')
    const lastInstallMessageRef = useRef('')
    const lastRefreshMessageRef = useRef('')
    const deferredSearchValue = useDeferredValue(searchValue)
    const { data, error, isLoading, refetch } = useAppStoreApps()
    const { data: catalogsData, refetch: refetchCatalogs } = useAppStoreCatalogs()
    const { data: favoritesData, refetch: refetchFavorites } = useQuery<ProductAuthFavoritesResponse, Error>({
        queryKey: ['product-auth-favorites'],
        queryFn: fetchFavorites,
        staleTime: 10_000,
    })
    const { data: appStoreState, refetch: refetchAppStoreState } = useQuery<AppStoreStateResponse, Error>({
        queryKey: ['appstore-state'],
        queryFn: () => requestJson<AppStoreStateResponse>('/api/appstore/state'),
        staleTime: 30_000,
        refetchOnWindowFocus: true,
    })
    const { data: appStoreSyncStatus, refetch: refetchAppStoreSyncStatus } = useQuery<AppStoreSyncStatusResponse, Error>({
        queryKey: ['appstore-sync-status'],
        queryFn: () => requestJson<AppStoreSyncStatusResponse>('/api/appstore/sync/status'),
        staleTime: 0,
        refetchOnWindowFocus: true,
        refetchInterval: isRefreshingStore ? 2_000 : false,
    })

    const apps = data ?? []
    const catalogs = catalogsData ?? []
    const selectedAppCategoryItems = useMemo(() => {
        if (!selectedApp) {
            return []
        }

        return (selectedApp.catalogCollection?.items ?? []).map((subCategory) => {
            const mainCategory = subCategory.catalogCollection?.items?.[0]
            const catalog = catalogs.find((item) => item.key === mainCategory?.key)
            const catalogItem = catalog?.linkedFrom?.catalogCollection?.items?.find((item) => item.key === subCategory.key)

            return {
                mainCategory,
                subCategory,
                title: subCategory.title ?? catalogItem?.title ?? subCategory.key,
            }
        }).filter((category) => Boolean(category.title))
    }, [catalogs, selectedApp])
    const { data: myAppsData } = useMyApps()
    const resolvedLocale = i18n.resolvedLanguage ?? i18n.language ?? 'en'
    const effectiveIsLoading = isLoading || isLocalRefreshing
    const effectiveIsSyncRunning = isRefreshingStore || appStoreSyncStatus?.status === 'running'
    const lastSyncedAt = appStoreSyncStatus?.lastSyncedAt ?? appStoreState?.lastSyncedAt
    const areAppStoreAssetsUnavailable = appStoreState?.assetsStatus === 'unavailable' || appStoreState?.assetsStatus === 'updating'
    const appStoreNotice = resolveAppStoreNotice(appStoreState?.syncStatus, appStoreState?.assetsStatus, appStoreState?.lastSyncErrorCode)
    const appStoreIncompatibilityDetail = appStoreState?.incompatibility?.upgradeRequired ? (
        <>
            {t('appStorePage.incompatibility.detailPrefix')}
            <Link
                component={RouterLink}
                to="/settings#version-and-upgrade"
                sx={{ color: 'primary.main', textDecoration: 'underline', textUnderlineOffset: '2px' }}
            >
                {t('appStorePage.incompatibility.action')}
            </Link>
            {t('appStorePage.incompatibility.detailSuffix')}
        </>
    ) : t('appStorePage.incompatibility.unsupportedContract')
    const syncFailureMessage = appStoreNotice?.failureKind
        ? t(APP_STORE_SYNC_FAILURE_MESSAGE_KEYS[appStoreNotice.failureKind])
        : null
    const appStoreNoticeDetail = appStoreNotice?.detailKind === 'incompatible'
        ? appStoreIncompatibilityDetail
        : appStoreNotice?.detailKind === 'assetsUnavailable'
            ? t('appStorePage.feedback.assetsUnavailable')
            : syncFailureMessage ?? t(APP_STORE_SYNC_FAILURE_MESSAGE_KEYS.unknown)
    const appStoreNoticeContent = (
        <>
            <Box component="span">{appStoreNoticeDetail}</Box>
            {appStoreNotice?.detailKind === 'assetsUnavailable' && syncFailureMessage ? (
                <Box component="span" sx={{ display: 'block', mt: 0.5 }}>
                    {syncFailureMessage}
                </Box>
            ) : null}
        </>
    )
    const appStoreNoticeAction = syncFailureMessage ? (
        <Button color="inherit" size="small" disabled={effectiveIsSyncRunning} onClick={() => void handleRefreshStore()}>
            {t('appStorePage.states.retry')}
        </Button>
    ) : undefined

    const [isRelatedSectionCollapsed, setIsRelatedSectionCollapsed] = useState(false)
    const [isAllAppsSectionCollapsed, setIsAllAppsSectionCollapsed] = useState(false)
    const formattedFullSyncAt = formatFullSyncTimestamp(lastSyncedAt, resolvedLocale)
    const sourceParam = searchParams.get('source')
    const selectedInstallSource: InstallSourceKey = lockedInstallSource ?? (sourceParam === 'compose' ? 'compose' : 'marketplace')
    const quickAppKey = searchParams.get('app')?.trim().toLowerCase() ?? ''
    const directOpenAppKey = typeof location.state === 'object' && location.state && 'openAppKey' in location.state && typeof location.state.openAppKey === 'string'
        ? location.state.openAppKey.trim().toLowerCase()
        : ''
    const contentScopeContainer = getContentScopeContainer()
    // Overlays are portalled out of the content area, so the rectangle they are anchored to has to
    // follow every layout change instead of being captured once when a dialog opens.
    const { rect: contentViewportRect, refresh: refreshContentViewport } = useContentScopeRect(contentScopeContainer)
    const favoriteSet = useMemo(() => new Set((favoritesData?.favorites ?? []).map((item) => item.toLowerCase())), [favoritesData?.favorites])
    const canonicalSelectedApp = useMemo(() => {
        const selectedAppKey = (selectedApp?.key ?? '').toLowerCase()
        return selectedAppKey
            ? apps.find((app) => app.app_origin === selectedApp?.app_origin && (app.key ?? '').toLowerCase() === selectedAppKey)
            : undefined
    }, [apps, selectedApp])
    const selectedAppSettings = canonicalSelectedApp?.settings ?? selectedApp?.settings ?? {}
    const selectedAppProfiles = canonicalSelectedApp?.profiles ?? selectedApp?.profiles ?? {}
    const selectedProfileTemplateSettings = selectedInstallProfile
        ? selectedAppProfiles[selectedInstallProfile]?.settings ?? {}
        : {}
    const externalDatabaseHelp = canonicalSelectedApp?.help?.db ?? selectedApp?.help?.db ?? ''
    const isExternalDatabaseProfile = Boolean(
        selectedInstallProfile && selectedAppProfiles[selectedInstallProfile]?.is_external_database,
    )
    const replacedServices = isExternalDatabaseProfile && selectedInstallProfile
        ? selectedAppProfiles[selectedInstallProfile]?.replaced_services ?? []
        : []
    const activeAccess = selectedPorts?.filter((group) => !replacedServices.includes(group.service))
    const hasAccessStep = selectedServiceInstall ? (activeAccess?.length ?? 0) > 0 : true
    const hasBindableAccess = selectedServiceInstall ? Boolean(activeAccess?.some((group) => group.can_bind_domain)) : true
    const externalDatabaseSettingKeys = [
        'W9_DB_HOST_SET',
        'W9_DB_PORT_SET',
        'W9_DB_NAME_SET',
        'W9_DB_USER_SET',
        'W9_DB_PASSWORD_SET',
    ]
    const effectiveInstallSettings = useMemo(
        () => {
            if (!selectedInstallProfile) {
                return Object.keys(installSettings).length > 0 ? installSettings : selectedAppSettings
            }

            return {
                ...selectedAppSettings,
                ...selectedProfileTemplateSettings,
                ...(profileInstallSettings[selectedInstallProfile] ?? {}),
            }
        },
        [installSettings, profileInstallSettings, selectedAppSettings, selectedInstallProfile, selectedProfileTemplateSettings],
    )
    const sharedInstallSettings = Object.entries(effectiveInstallSettings).filter(
        ([key]) => !isExternalDatabaseProfile || !externalDatabaseSettingKeys.includes(key),
    )
    const displayedProfileInstallSettings = externalDatabaseSettingKeys
        .filter((key) => Object.hasOwn(selectedProfileTemplateSettings, key))
        .map((key) => [key, effectiveInstallSettings[key] ?? ''] as [string, string])
    function getDatabaseSettingLabel(key: string) {
        const label = t(`appStorePage.install.databaseFields.${key}`, { defaultValue: '' })
        return label || getInstallSettingLabel(key, t)
    }

    function getExternalDatabaseValidationErrors(settings: Record<string, string>, settingKeys: string[]) {
        const errors: Record<string, string> = {}
        for (const key of settingKeys) {
            if (!settings[key]?.trim()) {
                errors[key] = t('appStorePage.install.databaseValidation.required', { name: getDatabaseSettingLabel(key) })
            }
        }
        const host = settings.W9_DB_HOST_SET?.trim() ?? ''
        if (host && (host.includes('://') || /\s/.test(host))) {
            errors.W9_DB_HOST_SET = t('appStorePage.install.databaseValidation.hostInvalid')
        }
        const port = Number(settings.W9_DB_PORT_SET)
        if (settings.W9_DB_PORT_SET?.trim() && (!Number.isInteger(port) || port < 1 || port > 65535)) {
            errors.W9_DB_PORT_SET = t('appStorePage.install.databaseValidation.portInvalid')
        }
        return errors
    }

    function getDatabaseConnectionSignature(profile: string, settings: Record<string, string>, settingKeys: string[]) {
        return [profile, ...settingKeys.map((key) => settings[key] ?? '')].join('\u0000')
    }

    const databaseOptions = selectedServiceInstall?.database_options ?? []
    const externalDatabaseModeOf = (option: AppStoreDatabaseOption) => (
        externalDatabaseModes[option.service] ?? (option.external_only ? 'external' : 'internal')
    )
    const externalDatabaseFormOf = (option: AppStoreDatabaseOption) => (
        externalDatabaseForms[option.service] ?? defaultExternalDatabaseForm(option)
    )
    const hasExternalDatabaseSelection = databaseOptions.some(option => externalDatabaseModeOf(option) === 'external')
    const externalDatabaseFieldLabel = (option: AppStoreDatabaseOption, field: 'host' | 'port' | 'database' | 'user' | 'password') => {
        if (field === 'database' && !option.database_required) return t('appStorePage.install.databaseOptions.optionalName')
        const keys = {
            host: 'W9_DB_HOST_SET',
            port: 'W9_DB_PORT_SET',
            database: 'W9_DB_NAME_SET',
            user: 'W9_DB_USER_SET',
            password: 'W9_DB_PASSWORD_SET',
        } as const
        return t(`appStorePage.install.databaseFields.${keys[field]}`)
    }
    const validateExternalDatabaseForm = (option: AppStoreDatabaseOption, form: ExternalDatabaseFormValue) => {
        const errors: Record<string, string> = {}
        const required = (field: 'host' | 'port' | 'database' | 'user' | 'password') => (
            t('appStorePage.install.databaseValidation.required', { name: externalDatabaseFieldLabel(option, field) })
        )
        const host = form.host.trim()
        if (!host) errors.host = required('host')
        else if (host.includes('://') || /\s/.test(host)) errors.host = t('appStorePage.install.databaseValidation.hostInvalid')
        const rawPort = form.port.trim()
        if (!rawPort) errors.port = required('port')
        else if (!/^\d{1,5}$/.test(rawPort) || Number(rawPort) < 1 || Number(rawPort) > 65535) {
            errors.port = t('appStorePage.install.databaseValidation.portInvalid')
        }
        if (option.database_required && !form.database.trim()) errors.database = required('database')
        if (!form.user.trim()) errors.user = required('user')
        if (!form.password) errors.password = required('password')
        return errors
    }
    const getV3ExternalDatabaseSelections = () => {
        const selections: Record<string, ExternalDatabaseSelectionPayload> = {}
        for (const option of databaseOptions) {
            if (externalDatabaseModeOf(option) !== 'external') continue
            const form = externalDatabaseFormOf(option)
            const errors = validateExternalDatabaseForm(option, form)
            if (Object.keys(errors).length > 0) {
                setInstallFieldErrors({
                    externalDatabases: Object.fromEntries(Object.entries(errors).map(([field, message]) => (
                        [`${option.service}.${field}`, message]
                    ))),
                })
                setInstallError(Object.values(errors)[0] ?? null)
                return null
            }
            const signature = externalDatabaseFormSignature(option.service, form)
            if (testedExternalDatabaseSignatures[option.service] !== signature) {
                setInstallError(t('appStorePage.install.databaseConnection.testRequired'))
                return null
            }
            const database = form.database.trim()
            selections[option.service] = {
                driver: form.driver,
                host: form.host.trim(),
                port: Number(form.port.trim()),
                ...(database ? { database } : {}),
                user: form.user.trim(),
                password: form.password,
            }
        }
        return selections
    }
    const updateExternalDatabaseMode = (service: string, mode: 'internal' | 'external') => {
        setExternalDatabaseModes(currentValue => ({ ...currentValue, [service]: mode }))
        setTestedExternalDatabaseSignatures(currentValue => {
            if (!(service in currentValue)) return currentValue
            const next = { ...currentValue }
            delete next[service]
            return next
        })
        setInstallError(null)
        setInstallFeedback(null)
        setInstallFieldErrors(currentValue => ({ ...currentValue, externalDatabases: undefined }))
    }
    const updateExternalDatabaseForm = (service: string, patch: Partial<ExternalDatabaseFormValue>) => {
        setExternalDatabaseForms(currentValue => ({
            ...currentValue,
            [service]: { ...(currentValue[service] ?? defaultExternalDatabaseForm({ service })), ...patch },
        }))
        setTestedExternalDatabaseSignatures(currentValue => {
            if (!(service in currentValue)) return currentValue
            const next = { ...currentValue }
            delete next[service]
            return next
        })
        setInstallError(null)
        setInstallFieldErrors(currentValue => ({ ...currentValue, externalDatabases: undefined }))
    }
    const handleTestExternalDatabase = async (option: AppStoreDatabaseOption) => {
        if (!selectedApp) return
        const form = externalDatabaseFormOf(option)
        const errors = validateExternalDatabaseForm(option, form)
        if (Object.keys(errors).length > 0) {
            setInstallFieldErrors(currentValue => ({
                ...currentValue,
                externalDatabases: Object.fromEntries(Object.entries(errors).map(([field, message]) => (
                    [`${option.service}.${field}`, message]
                ))),
            }))
            setInstallError(Object.values(errors)[0] ?? null)
            return
        }
        setExternalDatabaseTestingService(option.service)
        setTestedExternalDatabaseSignatures(currentValue => {
            if (!(option.service in currentValue)) return currentValue
            const next = { ...currentValue }
            delete next[option.service]
            return next
        })
        setInstallError(null)
        setInstallFeedback(null)
        try {
            await testV3ExternalDatabaseConnection(selectedApp, selectedVersion, option.service, form)
            setTestedExternalDatabaseSignatures(currentValue => ({
                ...currentValue,
                [option.service]: externalDatabaseFormSignature(option.service, form),
            }))
            setInstallFeedback({ severity: 'success', message: t('appStorePage.install.databaseConnection.success') })
        } catch (error) {
            const message = error instanceof Error ? error.message : t('appStorePage.install.databaseConnection.failed')
            setInstallToastRevision(currentValue => currentValue + 1)
            setInstallError(
                /Unable to connect to the specified database\.?/i.test(message)
                    ? t('appStorePage.install.databaseConnection.failed')
                    : /The connected database version is not supported/i.test(message)
                        ? t('appStorePage.install.databaseConnection.versionUnsupported')
                        : message,
            )
        } finally {
            setExternalDatabaseTestingService(null)
        }
    }

    useEffect(() => {
        const modes: Record<string, 'internal' | 'external'> = {}
        const forms: Record<string, ExternalDatabaseFormValue> = {}
        for (const option of selectedServiceInstall?.database_options ?? []) {
            modes[option.service] = option.external_only ? 'external' : 'internal'
            forms[option.service] = defaultExternalDatabaseForm(option)
        }
        setExternalDatabaseModes(modes)
        setExternalDatabaseForms(forms)
        setTestedExternalDatabaseSignatures({})
        setExternalDatabaseTestingService(null)
    }, [selectedServiceInstall])

    const installedOfficialAppNames = useMemo(() => {
        const myApps = myAppsData ?? []
        return new Set(
            myApps
                .filter((app: MyApp) => app.app_official && app.app_name)
                .map((app: MyApp) => (app.app_name ?? '').replace(/^['"]|['"]$/g, '').toLowerCase()),
        )
    }, [myAppsData])

    const relatedApps = useMemo(() => {
        if (installedOfficialAppNames.size === 0 || apps.length === 0) return []
        const officialApps = apps.filter((app) => app.app_origin !== 'local')

        const seen = new Set<string>()
        const result: AppStoreApp[] = []

        // Include installed apps themselves first
        for (const app of officialApps) {
            const appKey = (app.key ?? '').toLowerCase()
            if (!installedOfficialAppNames.has(appKey)) continue
            if (seen.has(appKey)) continue
            seen.add(appKey)
            result.push(app)
        }

        // Then collect their related apps
        for (const app of officialApps) {
            const appKey = (app.key ?? '').toLowerCase()
            if (!installedOfficialAppNames.has(appKey)) continue

            const items = app.relatedAppsCollection?.items ?? []
            for (const item of items) {
                const relatedKey = (item.key ?? '').toLowerCase()
                if (!relatedKey || seen.has(relatedKey)) continue
                seen.add(relatedKey)

                const relatedApp = officialApps.find((a) => (a.key ?? '').toLowerCase() === relatedKey)
                if (relatedApp) {
                    result.push(relatedApp)
                }
            }
        }

        return result
    }, [apps, installedOfficialAppNames])
    const currentHostname = typeof window === 'undefined' ? '' : window.location.hostname
    const isDarkMode = colorMode === 'dark'
    const palette = getSurfacePalette(isDarkMode)
    const appStoreControlTextSx = {
        fontSize: 14,
        fontWeight: 500,
        color: palette.text,
    }
    const appStoreMenuItemSx = {
        fontSize: 14,
        fontWeight: 500,
        color: palette.text,
        '&.Mui-selected': {
            backgroundColor: palette.accentSoft,
            color: palette.text,
        },
        '&.Mui-selected:hover': {
            backgroundColor: palette.accentSoft,
        },
    }
    const installDialogFieldSx = getSurfaceFieldSx(palette, { helperErrorColor: palette.danger })
    const externalDatabaseFieldSx = {
        ...installDialogFieldSx,
        '& .MuiInputBase-input': {
            ...appStoreControlTextSx,
            color: palette.text,
            WebkitTextFillColor: palette.text,
        },
    }
    const installDialogSelectMenuProps = {
        disablePortal: true,
        slotProps: {
            paper: {
                sx: {
                    borderRadius: 0,
                    mt: 0.5,
                    zIndex: 1501,
                    backgroundColor: palette.dialogBg,
                    color: palette.text,
                    border: `1px solid ${palette.borderStrong}`,
                    '& .MuiMenuItem-root': appStoreMenuItemSx,
                },
            },
        },
    } as const
    const domainSuffix = wildcardDomain ? `.${wildcardDomain}` : ''
    const usageOfGroup = (groupId: string) => {
        const group = (selectedPorts ?? []).find((item) => item.id === groupId)
        return group?.usage?.trim() || group?.endpoints?.find(endpoint => endpoint.roles?.length)?.roles?.[0] || groupId
    }
    const platformPrefixFor = (groupId: string, name = installName) => {
        const groups = (selectedPorts ?? []).map(group => ({ id: group.id, usage: usageOfGroup(group.id) }))
        return domainRecommendationBase(name || selectedApp?.key || 'app', groups.find(group => group.id === groupId), groups)
    }
    /** A port that has no value yet is only an error once the operator tried to install. */
    const accessPortFieldError = (groupId: string) => {
        const entry = serviceDomains[groupId]
        if (!entry?.open) return false
        if (accessPortPending[groupId]) return false
        const status = portCheckStates[`access-table:${groupId}`]
        if (status === 'invalid' || status === 'occupied') return true
        return installSubmitAttempted && !(entry.port ?? '').trim()
    }
    /**
     * Ask the platform range for a host port that no other row uses and that is actually free.
     * Nothing is bumped by hand: an occupied or duplicated answer is dropped and the next candidate
     * is requested, and when the range has nothing left the service's container port is tried.
     */
    const suggestAccessPort = async (groupId: string) => {
        const groups = selectedPorts ?? []
        const protocol: PortProtocol = groups.find((group) => group.id === groupId)?.protocol === 'udp' ? 'udp' : 'tcp'
        const usedPorts = (table = serviceDomainsRef.current, forProtocol: PortProtocol = protocol) => new Set(groups
            .filter((group) => group.id !== groupId && group.protocol === forProtocol && table[group.id]?.open)
            .map((group) => Number(table[group.id]?.port))
            .filter((port) => Number.isInteger(port) && port > 0))
        const assignPort = (port: number) => {
            const latest = serviceDomainsRef.current
            const target = latest[groupId]
            if (!target?.open || target.port) return
            if (usedPorts().has(port)) return
            autoSuggestedPortsRef.current[groupId] = String(port)
            // Updated eagerly: the next request in this batch reads the ref, not the state.
            serviceDomainsRef.current = { ...latest, [groupId]: { ...target, port: String(port) } }
            setServiceDomains((current) => {
                const entryToFill = current[groupId]
                if (!entryToFill?.open || entryToFill.port) return current
                if (usedPorts(current).has(port)) return current
                return { ...current, [groupId]: { ...entryToFill, port: String(port) } }
            })
        }

        const entry = serviceDomainsRef.current[groupId]
        if (!entry?.open || entry.port) return
        const suggested = await recommendPortForGroup({
            targetId: groupId,
            groups,
            state: {
                isOpen: (id) => Boolean(serviceDomainsRef.current[id]?.open),
                getPort: (id) => serviceDomainsRef.current[id]?.port ?? null,
            },
            isCancelled: () => {
                const current = serviceDomainsRef.current[groupId]
                return !current?.open || Boolean(current.port)
            },
        })
        if (suggested !== null) assignPort(suggested)
    }

    const markAccessPortPending = (groupIds: string[], pending: boolean) => {
        setAccessPortPending((current) => {
            const next = { ...current }
            for (const groupId of groupIds) {
                if (pending) next[groupId] = true
                else delete next[groupId]
            }
            return next
        })
    }
    /** The plug in the port cell only publishes or unpublishes that group's port. */
    const toggleGroupPort = (groupId: string) => {
        const currentTable = serviceDomainsRef.current
        const entry = currentTable[groupId] ?? { open: false, port: '', platformHost: null, customs: [] }
        const willOpen = !entry.open
        // Closing drops the port, so opening always asks for a fresh one: the old value may have been
        // taken meanwhile, and keeping it would leave gaps in the platform range.
        delete autoSuggestedPortsRef.current[groupId]
        serviceDomainsRef.current = { ...currentTable, [groupId]: { ...entry, open: willOpen, port: '' } }
        setServiceDomains((current) => {
            const currentEntry = current[groupId] ?? { open: false, port: '', platformHost: null, customs: [] }
            return { ...current, [groupId]: { ...currentEntry, open: !currentEntry.open, port: '' } }
        })
        setPortCheckStates((current) => {
            const cleared = { ...current }
            delete cleared[`access-table:${groupId}`]
            return cleared
        })
        if (!willOpen) return
        markAccessPortPending([groupId], true)
        void suggestAccessPort(groupId).finally(() => markAccessPortPending([groupId], false))
    }

    /** With a wildcard domain configured, the first domain of a group is its recommended host. */
    /** Hosts already used in this dialog; one group can be skipped when it is the one
        being suggested for. */
    const usedDomainHosts = (skipGroupId?: string) => {
        const hosts = new Set<string>()
        for (const [id, item] of Object.entries(serviceDomainsRef.current)) {
            if (skipGroupId && id === skipGroupId) continue
            const values = [item.platformHost ?? '', ...item.customs]
            for (const value of values) {
                const host = normalizeCustomDomain(value)
                if (host) hosts.add(host.toLowerCase())
            }
        }
        return hosts
    }

    /** Readable candidates (app, app1, app2 ...) that are still free in this dialog. */
    const candidatePlatformHosts = (base: string, used: Set<string>) => {
        return domainRecommendationCandidates(base, domainSuffix, used)
    }

    /** First candidate the platform reports as free, so the default can really install. */
    const suggestFreePlatformHost = async (base: string, skipGroupId?: string) => {
        const candidates = candidatePlatformHosts(base, usedDomainHosts(skipGroupId))
        const fallback = candidates[0] ?? `${base}${domainSuffix}`
        if (candidates.length === 0) return fallback
        try {
            const result = await checkDomains(candidates, domainExpectedHost, { fresh: true })
            setDomainCheck((current) => ({ ...current, ...result }))
            return candidates.find((host) => result[host]?.status === 'ok')
                ?? candidates.find((host) => result[host]?.status !== 'conflict')
                ?? fallback
        } catch {
            // An environment without DNS lookup cannot be checked; keep the local pick.
            return fallback
        }
    }

    const addServiceDomain = (groupId: string) => {
        const entry = serviceDomainsRef.current[groupId] ?? { open: false, port: '', platformHost: null, customs: [] }
        const bindable = (selectedPorts ?? []).find((group) => group.id === groupId)?.can_bind_domain !== false
        if (!entry.platformHost && entry.customs.length === 0 && wildcardDomain && bindable) {
            // Reaching the app through the domain makes the host port unnecessary.
            void suggestFreePlatformHost(platformPrefixFor(groupId), groupId).then((host) => {
                setServiceDomains((current) => {
                    const target = current[groupId] ?? entry
                    if (target.platformHost || target.customs.length > 0) return current
                    return { ...current, [groupId]: { ...target, platformHost: host, open: false } }
                })
            })
            return
        }
        if (entry.customs.length >= MAX_CUSTOM_DOMAINS) return
        if (!wildcardDomain) {
            setServiceDomains((current) => {
                const target = current[groupId] ?? entry
                return { ...current, [groupId]: { ...target, customs: [...target.customs, ''], open: false } }
            })
            return
        }
        const base = platformPrefixFor(groupId)
        void suggestFreePlatformHost(base).then((host) => {
            setServiceDomains((current) => {
                const target = current[groupId] ?? entry
                if (target.customs.length >= MAX_CUSTOM_DOMAINS) return current
                const taken = new Set(
                    Object.values(current).flatMap((item) => [
                        normalizeCustomDomain(item.platformHost ?? ''),
                        ...item.customs.map((value) => normalizeCustomDomain(value)),
                    ]).filter(Boolean).map((value) => value.toLowerCase()),
                )
                const suggestion = taken.has(host.toLowerCase())
                    ? candidatePlatformHosts(base, taken)[0]
                    : host
                if (!suggestion || taken.has(suggestion.toLowerCase())) return current
                return { ...current, [groupId]: { ...target, customs: [...target.customs, suggestion], open: false } }
            })
        })
    }
    const automaticServiceDomains = useRef<Record<string, string>>({})
    const preparedDomainName = useRef<string | null>(null)
    const [isPreparingDomains, setIsPreparingDomains] = useState(false)
    const updateServiceDomain = (groupId: string, index: number, value: string) => {
        if (index === -1) delete automaticServiceDomains.current[groupId]
        setServiceDomains((current) => {
            const entry = current[groupId] ?? { open: false, port: '', platformHost: null, customs: [] }
            if (index === -1) {
                return { ...current, [groupId]: { ...entry, platformHost: value } }
            }
            const customs = [...entry.customs]
            customs[index] = value
            return { ...current, [groupId]: { ...entry, customs } }
        })
    }
    const removeServiceDomain = (groupId: string, kind: 'platform' | 'custom', index: number) => {
        if (kind === 'platform') delete automaticServiceDomains.current[groupId]
        const entry = serviceDomains[groupId] ?? { open: false, port: '', platformHost: null, customs: [] }
        const next = kind === 'platform'
            ? { ...entry, platformHost: null }
            : { ...entry, customs: entry.customs.filter((_, i) => i !== index) }
        // Without a domain the gateway can no longer reach the app, so keep the host port open.
        const stillHasDomain = Boolean(next.platformHost) || next.customs.some((value) => value.trim())
        if (stillHasDomain) {
            setServiceDomains((current) => ({ ...current, [groupId]: next }))
            return
        }
        const groups = selectedPorts ?? []
        const protocol = groups.find((group) => group.id === groupId)?.protocol
        const keptPort = (next.port ?? '').trim()
        const taken = groups.some((group) => group.id !== groupId && group.protocol === protocol
            && serviceDomains[group.id]?.open && Number(serviceDomains[group.id]?.port) === Number(keptPort))
        const resolvedPort = taken ? '' : keptPort
        serviceDomainsRef.current = { ...serviceDomainsRef.current, [groupId]: { ...next, open: true, port: resolvedPort } }
        setServiceDomains((current) => ({ ...current, [groupId]: { ...next, open: true, port: resolvedPort } }))
        if (!resolvedPort) {
            markAccessPortPending([groupId], true)
            void suggestAccessPort(groupId).finally(() => markAccessPortPending([groupId], false))
        }
    }

    useEffect(() => {
        if (!isInstallMode || !selectedApp) return
        setShowOtherServices(false)
        const groups = selectedPorts ?? []
        const next: Record<string, { open: boolean; port: string; platformHost: string | null; customs: string[] }> = {}
        automaticServiceDomains.current = {}
        preparedDomainName.current = null
        for (const group of groups) {
            const secureDirect = group.endpoints?.some(({ scheme }) => scheme === 'https' || scheme === 'wss') ?? false
            const open = group.public && !group.requireDomain && (!group.requireHttps || secureDirect)
            next[group.id] = {
                open,
                // Always ask the platform port range for a free port; the compose mapping is only the
                // upstream default and can be occupied on this host.
                port: '',
                platformHost: null,
                customs: [],
            }
        }
        if (!selectedPorts && !selectedApp.service_install_versions) {
            next.__app = { open: true, port: '', platformHost: wildcardDomain ? (installName || 'app') : null, customs: [] }
        }
        setServiceDomains(next)
        serviceDomainsRef.current = next
        setInstallSubmitAttempted(false)

        // Host ports come from the platform range, exactly like the install settings do.
        const missing = groups.filter(group => next[group.id].open && !(wildcardDomain && group.can_bind_domain !== false))
        if (missing.length > 0) {
            let cancelled = false
            const missingGroupIds = missing.map((group) => group.id)
            markAccessPortPending(missingGroupIds, true)
            void (async () => {
                for (const groupId of missingGroupIds) {
                    if (cancelled) return
                    await suggestAccessPort(groupId)
                }
            })().finally(() => markAccessPortPending(missingGroupIds, false))
            return () => { cancelled = true }
        }
    }, [isInstallMode, selectedApp, selectedPorts, selectedDist, selectedVersion, wildcardDomain])
    async function prepareServiceDomains(name: string) {
        if (!domainSuffix || preparedDomainName.current === name) return
        const groups = (selectedPorts ?? []).filter(group => group.can_bind_domain !== false)
        const initial = preparedDomainName.current === null
        const occupied = usedDomainHosts()
        for (const host of Object.values(automaticServiceDomains.current)) occupied.delete(host.toLowerCase())
        const recommendations: Record<string, string> = {}
        for (const group of groups) {
            const entry = serviceDomainsRef.current[group.id]
            if (!entry || (!initial && entry.platformHost !== automaticServiceDomains.current[group.id])) continue
            const candidates = candidatePlatformHosts(platformPrefixFor(group.id, name), occupied)
            const host = await firstAvailableDomain(candidates).catch(() => null)
            if (host) {
                recommendations[group.id] = host
                occupied.add(host.toLowerCase())
            }
        }
        const next = { ...serviceDomainsRef.current }
        for (const group of groups) {
            const entry = next[group.id]
            const host = recommendations[group.id]
            if (entry && host) next[group.id] = { ...entry, platformHost: host, open: initial ? false : entry.open }
        }
        automaticServiceDomains.current = recommendations
        preparedDomainName.current = name
        serviceDomainsRef.current = next
        setServiceDomains(next)
        for (const group of groups) {
            if (next[group.id]?.open && !next[group.id].port) {
                markAccessPortPending([group.id], true)
                await suggestAccessPort(group.id).finally(() => markAccessPortPending([group.id], false))
            }
        }
    }

    const availableVersions = installDistributions.find(({ dist }) => dist === selectedDist)?.versions ?? []
    const installSelectionValid = availableVersions.includes(selectedVersion)
        && (!selectedApp?.service_install_versions || Boolean(selectedServiceInstall))
    const registryAuthValid = !requiresImageAuth || (Boolean(registryUsername.trim()) && Boolean(registryPassword))
    // Readiness must come from the local image check alone: a historical `success` on the task can
    // outlive the images themselves (pruned or removed), which would advertise an app as ready when
    // the install would still have to pull.
    const isPrewarmReady = Boolean(prewarmStatus?.ready)
    const isPrewarmActive = prewarmQueueState === 'queued' || prewarmQueueState === 'running'
    // An in-flight pull outranks the local image check. Images can already be present while a task is
    // still running, and showing "Images ready" then contradicted the task list, which reported the
    // very same pull as still in progress.
    const prewarmChipState: PrewarmStatusState | null = isPrewarmActive
        ? prewarmQueueState
        : prewarmQueueState === 'cancelled' || prewarmQueueState === 'failed'
            ? prewarmQueueState
            : isPrewarmReady
                ? 'success'
                : null
    const prewarmChipLabel = prewarmChipState
        ? t(`appStorePage.install.prewarm.${PREWARM_LABEL_KEYS[prewarmChipState]}`)
        : null
    // The dropdown stays narrow so the pull status reads as a sibling of the version rather than a
    // second full-width field. Solid chips with white text stay legible in both color modes.
    const versionFieldSx = {
        ...installDialogFieldSx,
        width: '100%',
        '& .MuiSelect-select': {
            ...appStoreControlTextSx,
            color: palette.text,
        },
    } as const
    const effectiveVersionLabel = availableVersions.length > 1
        ? selectedVersion
        : availableVersions[0] ?? selectedVersion
    const showLatestVersionWarning = effectiveVersionLabel.toLowerCase() === 'latest'

    // One badge carries both the pull state and the action: with no state nothing was pulled yet, so
    // the badge reads "prewarm"; once a task exists, the same badge opens the task list.
    const handlePrewarmBadgeClick = () => {
        if (!prewarmStatus || isSubmittingPrewarm) return
        if (prewarmChipState) {
            const params = new URLSearchParams({ view: 'image-prewarm', app: selectedApp?.key ?? '', version: selectedVersion })
            navigate(`/cronjob?${params.toString()}`)
            return
        }
        requestImagePrewarm()
    }
    const prewarmStatusNode = prewarmStatus && !requiresImageAuth ? (
        <PrewarmStatusChip
            fontSize={12}
            height={22}
            label={isSubmittingPrewarm
                ? t('appStorePage.install.prewarm.submitting')
                : prewarmChipLabel ?? t('appStorePage.install.prewarm.action')}
            onClick={handlePrewarmBadgeClick}
            state={prewarmChipState ?? 'idle'}
            title={prewarmChipState ? t('appStorePage.install.prewarm.viewTask') : t('appStorePage.install.prewarm.action')}
            variant="tonal"
        />
    ) : null
    const syncStatusTitle = effectiveIsSyncRunning ? t('appStorePage.actions.refreshing') : t('appStorePage.actions.refresh')
    const keywordMatchedApps = useMemo(() => apps.filter((app) => matchesAppStoreSearch(app, deferredSearchValue)), [apps, deferredSearchValue])
    const mainCategoryCounts = useMemo(() => {
        const counts = new Map<string, number>()

        counts.set('all', keywordMatchedApps.length)
        for (const catalog of catalogs) {
            const catalogKey = catalog.key ?? ''
            if (!catalogKey) {
                continue
            }

            counts.set(catalogKey, keywordMatchedApps.filter((app) => matchesLegacyMainCatalog(app, catalogKey)).length)
        }

        return counts
    }, [catalogs, keywordMatchedApps])
    const mainCategories = useMemo<CatalogOption[]>(
        () => [
            {
                key: 'all',
                title: t('appStorePage.filters.allMainCategories'),
                count: mainCategoryCounts.get('all') ?? 0,
            },
            ...catalogs
                .map((catalog) => {
                    const key = catalog.key ?? ''
                    if (!key) {
                        return null
                    }

                    return {
                        key,
                        title: catalog.title ?? key,
                        count: mainCategoryCounts.get(key) ?? 0,
                    }
                })
                .filter((catalog): catalog is CatalogOption => Boolean(catalog)),
        ],
        [catalogs, mainCategoryCounts, t],
    )
    const appsInSelectedMainCategory = useMemo(
        () => keywordMatchedApps.filter((app) => matchesLegacyMainCatalog(app, selectedMainCatalogKey)),
        [keywordMatchedApps, selectedMainCatalogKey],
    )
    const subCategoryCounts = useMemo(() => {
        const counts = new Map<string, number>()

        counts.set('all', appsInSelectedMainCategory.length)
        for (const catalog of getSubCatalogs(catalogs, selectedMainCatalogKey)) {
            const catalogKey = catalog.key ?? ''
            if (!catalogKey) {
                continue
            }

            counts.set(catalogKey, appsInSelectedMainCategory.filter((app) => matchesLegacySubCatalog(app, catalogKey)).length)
        }

        return counts
    }, [appsInSelectedMainCategory, catalogs, selectedMainCatalogKey])
    const subCategories = useMemo(
        () => [
            {
                key: 'all',
                title: t('appStorePage.filters.allSubCategories'),
                count: subCategoryCounts.get('all') ?? 0,
            },
            ...getSubCatalogs(catalogs, selectedMainCatalogKey)
                .map((catalog) => {
                    const key = catalog.key ?? ''
                    if (!key) {
                        return null
                    }

                    return {
                        key,
                        title: catalog.title ?? key,
                        count: subCategoryCounts.get(key) ?? 0,
                    }
                })
                .filter((catalog): catalog is CatalogOption => Boolean(catalog)),
        ],
        [catalogs, selectedMainCatalogKey, subCategoryCounts, t],
    )
    const resultsSectionTitle = useMemo(() => {
        const segments = [t('appStorePage.results.allAppsSectionTitle')]
        const selectedMainCategory = mainCategories.find((category) => category.key === selectedMainCatalogKey)
        const selectedSubCategory = subCategories.find((category) => category.key === selectedSubCatalogKey)

        if (selectedMainCategory && selectedMainCategory.key !== 'all') {
            segments.push(selectedMainCategory.title)
        }

        if (selectedSubCategory && selectedSubCategory.key !== 'all') {
            segments.push(selectedSubCategory.title)
        }

        return segments.join(' / ')
    }, [mainCategories, selectedMainCatalogKey, selectedSubCatalogKey, subCategories, t])

    const filteredApps = useMemo(
        () =>
            apps.filter(
                (app) =>
                    matchesLegacyMainCatalog(app, selectedMainCatalogKey) &&
                    matchesLegacySubCatalog(app, selectedSubCatalogKey) &&
                    matchesAppStoreSearch(app, deferredSearchValue),
            ),
        [apps, deferredSearchValue, selectedMainCatalogKey, selectedSubCatalogKey],
    )
    const favoriteApps = useMemo(() => {
        const favoriteKeys = [...(favoritesData?.favorites ?? [])].reverse()
        const allAppMap = new Map(apps.map((app) => [(app.key ?? '').toLowerCase(), app]))

        return favoriteKeys
            .map((favoriteKey) => allAppMap.get(favoriteKey.toLowerCase()))
            .filter((app): app is AppStoreApp => Boolean(app))
    }, [apps, favoritesData?.favorites])
    const favoriteListAriaLabel = t('appStorePage.actions.favoriteList', { count: favoriteApps.length })
    const installSourceOptions: Array<{ key: InstallSourceKey; label: string; description: string }> = [
        {
            key: 'marketplace',
            label: t('appStorePage.sources.marketplace.label'),
            description: t('appStorePage.sources.marketplace.description'),
        },
        {
            key: 'compose',
            label: t('appStorePage.sources.compose.label'),
            description: t('appStorePage.sources.compose.description'),
        },
    ]
    const pageHeroDescription =
        selectedInstallSource === 'marketplace'
            ? t('appStorePage.hero.description')
            : t(`appStorePage.sources.${selectedInstallSource}.heroDescription`)
    const pageHeroTitle = selectedInstallSource === 'marketplace'
        ? undefined
        : installSourceOptions.find((option) => option.key === selectedInstallSource)?.label
    const selectedComposeMount = composeMountRows.find((row) => row.id === selectedComposeMountId) ?? composeMountRows[0] ?? null
    const showPageHero = selectedInstallSource === 'compose' && !hideInstallSourceSelector

    useEffect(() => {
        if (composeMountRows.some((row) => row.id === selectedComposeMountId)) {
            return
        }

        setSelectedComposeMountId(composeMountRows[0]?.id ?? 'mount-1')
    }, [composeMountRows, selectedComposeMountId])

    useEffect(() => {
        if (selectedMainCatalogKey === 'all') {
            setSelectedSubCatalogKey('all')
        }
    }, [selectedMainCatalogKey])

    useEffect(() => {
        let isActive = true

        const controller = new AbortController()
        const timeout = window.setTimeout(() => controller.abort(), 15_000)
        void fetch('/api/settings/domain', {
            signal: controller.signal,
            credentials: 'include',
            headers: {
                Accept: 'application/json',
            },
        })
            .then(async (response) => {
                if (!response.ok) {
                    throw new Error(`Failed to load domain settings: ${response.status}`)
                }

                return (await response.json()) as DomainSettingsResponse
            })
            .then((payload) => {
                if (!isActive) {
                    return
                }

                setWildcardDomain((payload.wildcard_domain ?? '').trim())
            })
            .catch(() => {
                if (!isActive) {
                    return
                }

                setWildcardDomain('')
            })
            .finally(() => {
                window.clearTimeout(timeout)
                if (isActive) setDomainSettingsPending(false)
            })

        return () => {
            isActive = false
            controller.abort()
            window.clearTimeout(timeout)
        }
    }, [])

    useEffect(() => {
        if (!isInstallMode) {
            portSuggestionCacheRef.current = {}
        }
    }, [isInstallMode])

    useEffect(() => {
        if (!selectedApp || !isInstallMode) {
            setInstallSeedAppKey(null)
            return
        }
        setInstallSeedAppKey(selectedApp.key ?? '')
        setInstallStep(0)

        // Restoring a remembered install form must not be re-seeded from the app template; that would
        // discard every value the operator had already typed.
        if (skipInstallSeedRef.current) {
            skipInstallSeedRef.current = false
            return
        }

        const distribution = getPreferredAppStoreInstallDistribution(selectedApp)
        const templateSettings = selectedApp.settings ?? {}
        const appProfiles = selectedApp.profiles ?? {}
        const isExternalDatabaseProfileMeta = (profile: string) => Boolean(appProfiles[profile]?.is_external_database)
        // Port keys are resolved per target: an external database profile keeps
        // W9_DB_PORT_SET as the remote database port, so it must not be blanked.
        const portKeysFor = (profileSettings: Record<string, string> | undefined, externalDatabase: boolean) =>
            Object.keys({ ...templateSettings, ...(profileSettings ?? {}) })
                .filter((key) => isPortSettingKey(key, { externalDatabase }))
        const blankPortsFor = (profileSettings: Record<string, string> | undefined, externalDatabase: boolean) =>
            Object.fromEntries(portKeysFor(profileSettings, externalDatabase).map((key) => [key, '']))
        const portKeys = portKeysFor(undefined, false)
        const blankPortSettings = blankPortsFor(undefined, false)
        setInstallName(normalizeInstallName(selectedApp.trademark ?? selectedApp.key ?? ''))
        setSelectedDist(distribution.dist)
        setSelectedVersion(getDefaultAppStoreInstallVersion(distribution.versions))
        setRegistryUsername('')
        setRegistryPassword('')
        setInstallSettings({ ...templateSettings, ...blankPortSettings })
        setSelectedInstallProfile(null)
        setProfileInstallSettings(
            Object.fromEntries(
                Object.entries(appProfiles).map(([profile, metadata]) => [
                    profile,
                    {
                        ...templateSettings,
                        ...(metadata.settings ?? {}),
                        ...blankPortsFor(metadata.settings, isExternalDatabaseProfileMeta(profile)),
                    },
                ]),
            ),
        )
        setInstallError(null)
        setInstallFieldErrors({})
        setPortCheckStates({})
        setPortRangeExhausted(false)
        setShowPortSuggestionSpinner(false)
        setIsPortSuggestionPending(false)
        setCustomDomains([])

        let suggestionActive = true
        let suggestionController: AbortController | null = null

        if (portKeys.length > 0) {
            const appKey = selectedApp.key ?? ''
            const toPortNumber = (value: string | undefined): number | null => {
                const parsed = Number((value ?? '').trim())
                return Number.isInteger(parsed) && parsed >= 1 && parsed <= 65535 ? parsed : null
            }
            // Port fields start empty and are filled with platform-assigned
            // ports; template values are only used when suggestions are
            // unavailable so the form stays usable offline.
            const fillEmptyPorts = (suggestions: PortSuggestion[]) => {
                const fillSettings = (currentValue: Record<string, string>, externalDatabase: boolean) => {
                    let changed = false
                    const nextValue = { ...currentValue }
                    for (const suggestion of suggestions) {
                        if (suggestion.port === null || !isPortSettingKey(suggestion.key, { externalDatabase }) || !(suggestion.key in nextValue) || (nextValue[suggestion.key] ?? '') !== '') {
                            continue
                        }
                        nextValue[suggestion.key] = String(suggestion.port)
                        changed = true
                    }
                    return changed ? nextValue : currentValue
                }
                setInstallSettings((currentValue) => fillSettings(currentValue, false))
                setProfileInstallSettings((currentValue) => {
                    let changed = false
                    const nextValue: Record<string, Record<string, string>> = {}
                    for (const [profile, settings] of Object.entries(currentValue)) {
                        const filledSettings = fillSettings(settings, isExternalDatabaseProfileMeta(profile))
                        nextValue[profile] = filledSettings
                        if (filledSettings !== settings) {
                            changed = true
                        }
                    }
                    return changed ? nextValue : currentValue
                })
            }
            const applySuggestions = (suggestions: PortSuggestion[]) => {
                fillEmptyPorts(suggestions)
                setPortRangeExhausted(suggestions.some((suggestion) => suggestion.port === null))
            }
            const templatePortSuggestions = portKeys.map((key) => ({ key, port: toPortNumber(templateSettings[key]) }))
            const cachedSuggestions = portSuggestionCacheRef.current[appKey]
            if (cachedSuggestions) {
                applySuggestions(cachedSuggestions)
            } else {
                // Port fields stay blank until suggestions arrive: wait for the response, show the
                // spinner only when it is slow, and fall back to template values if it stalls.
                const controller = new AbortController()
                suggestionController = controller
                setIsPortSuggestionPending(true)
                const timeoutTimer = window.setTimeout(() => controller.abort(), PORT_SUGGESTION_TIMEOUT_MS)
                portSuggestionSpinnerTimerRef.current = window.setTimeout(() => {
                    if (suggestionActive) {
                        setShowPortSuggestionSpinner(true)
                    }
                }, PORT_SUGGESTION_SPINNER_DELAY_MS)
                const clearSuggestionTimers = () => {
                    window.clearTimeout(timeoutTimer)
                    clearPortSuggestionSpinnerTimer()
                }
                void fetchPortSuggestions(portKeys, { signal: controller.signal })
                    .then((suggestions) => {
                        clearSuggestionTimers()
                        if (!suggestionActive) {
                            return
                        }
                        setShowPortSuggestionSpinner(false)
                        setIsPortSuggestionPending(false)
                        portSuggestionCacheRef.current[appKey] = suggestions
                        applySuggestions(suggestions)
                    })
                    .catch(() => {
                        clearSuggestionTimers()
                        if (!suggestionActive) {
                            return
                        }
                        setShowPortSuggestionSpinner(false)
                        setIsPortSuggestionPending(false)
                        fillEmptyPorts(templatePortSuggestions)
                        setPortRangeExhausted(false)
                    })
            }
        }

        return () => {
            suggestionActive = false
            suggestionController?.abort()
            clearPortSuggestionSpinnerTimer()
            setShowPortSuggestionSpinner(false)
            setIsPortSuggestionPending(false)
        }
    }, [isInstallMode, selectedApp])

    // One polling loop covers every case: the first load, a failed lookup, an in-flight pull and a
    // pull that finishes while the dialog is open. Splitting these across two effects meant a single
    // failed request left the field showing "Prewarm images" even when the images were present.
    const installOrigin = selectedApp?.app_origin === 'local' ? 'local' : 'official'
    const imageCheckKey = `${installOrigin}:${selectedApp?.key ?? ''}:${selectedDist}:${selectedVersion}`
    const imageCheckPending = isInstallMode && installSelectionValid && imageCheck?.key !== imageCheckKey
    const imageCheckFailed = isInstallMode && imageCheck?.key === imageCheckKey && imageCheck.state === 'failed'
    const installPreparationPending = isInstallMode && (installSeedAppKey !== selectedApp?.key || isPortSuggestionPending || imageCheckPending || domainSettingsPending || isPreparingDomains)

    useEffect(() => {
        setShowInstallPreparation(false)
        if (!installPreparationPending) return
        const timer = window.setTimeout(() => setShowInstallPreparation(true), 300)
        return () => window.clearTimeout(timer)
    }, [installPreparationPending, imageCheckKey])

    useEffect(() => {
        if (!selectedApp?.key || !isInstallMode || !installSelectionValid) {
            setPrewarmStatus(null)
            setPrewarmQueueState(null)
            setImageCheck(null)
            return
        }
        if (installSeedAppKey !== selectedApp.key) return
        let cancelled = false
        let pollTimer: ReturnType<typeof window.setTimeout> | undefined
        let controller: AbortController | undefined
        let hasResult = false
        setPrewarmStatus(null)
        setPrewarmQueueState(null)
        setImageCheck(null)

        const load = async () => {
            controller = new AbortController()
            const timeout = window.setTimeout(() => controller?.abort(), 15_000)
            try {
                const status = await requestJson<ImagePrewarmStatus>(
                    `/api/apps/images/prewarm/status?${new URLSearchParams({
                        app_name: selectedApp.key!, version: selectedVersion, dist: selectedDist, origin: installOrigin,
                    })}`,
                    { method: 'GET', signal: controller.signal },
                )
                if (cancelled) return
                hasResult = true
                setPrewarmStatus(status)
                setImageCheck({ key: imageCheckKey, state: 'ready' })
                // The task's own state must survive even when the images are already present.
                // Collapsing it to `success` whenever `ready` was true hid an in-flight pull and made
                // this field disagree with the task list, which showed the same pull as running.
                setPrewarmQueueState(status.task?.queue_state ?? null)
            } catch {
                if (!cancelled && !hasResult) setImageCheck({ key: imageCheckKey, state: 'failed' })
            } finally {
                window.clearTimeout(timeout)
                if (!cancelled) pollTimer = window.setTimeout(() => void load(), 5_000)
            }
        }

        void load()
        return () => {
            cancelled = true
            controller?.abort()
            window.clearTimeout(pollTimer)
        }
    }, [isInstallMode, installSelectionValid, selectedApp?.key, selectedVersion, selectedDist, installOrigin, imageCheckKey, imageCheckRevision, installSeedAppKey])

    function clearPortSuggestionSpinnerTimer() {
        if (portSuggestionSpinnerTimerRef.current !== null) {
            window.clearTimeout(portSuggestionSpinnerTimerRef.current)
            portSuggestionSpinnerTimerRef.current = null
        }
    }

    // Keep the domain default in sync without re-seeding the install form after user edits.
    useEffect(() => {
        if (isInstallMode && selectedApp) {
            setIsDomainEnabled(Boolean(wildcardDomain))
        }
    }, [isInstallMode, selectedApp, wildcardDomain])

    function clearPortCheckState(key: string) {
        setPortCheckStates((currentValue) => {
            if (!(key in currentValue)) {
                return currentValue
            }
            const nextValue = { ...currentValue }
            delete nextValue[key]
            return nextValue
        })
    }

    async function handlePortCheck(key: string, rawValue: string, protocol?: PortProtocol) {
        const trimmedValue = rawValue.trim()
        const port = Number(trimmedValue)
        if (!/^\d+$/.test(trimmedValue) || !Number.isInteger(port) || port < 1 || port > 65535) {
            setPortCheckStates((currentValue) => ({ ...currentValue, [key]: 'invalid' }))
            return
        }

        setPortCheckStates((currentValue) => ({ ...currentValue, [key]: 'checking' }))
        try {
            const result = await checkPortAvailability(port, protocol)
            setPortCheckStates((currentValue) => ({ ...currentValue, [key]: result.available ? 'available' : 'occupied' }))
        } catch {
            setPortCheckStates((currentValue) => ({ ...currentValue, [key]: 'failed' }))
        }
    }

    function getPortCheckTooltip(status: PortCheckStatus | undefined, value: string) {
        const port = value.trim()
        if (status === 'checking') {
            return t('appStorePage.install.portCheck.checking')
        }
        if (status === 'available') {
            return t('appStorePage.install.portCheck.available', { port })
        }
        if (status === 'occupied') {
            return t('appStorePage.install.portCheck.occupied', { port })
        }
        if (status === 'failed') {
            return t('appStorePage.install.portCheck.failed')
        }
        if (status === 'invalid') {
            return t('appStorePage.install.portCheck.invalid')
        }
        return t('appStorePage.install.portCheck.check')
    }

    function renderPortCheckAdornment(key: string, value: string) {
        const status = portCheckStates[key]
        if (showPortSuggestionSpinner) {
            return (
                <InputAdornment position="end">
                    <CircularProgress aria-label={t('appStorePage.install.portCheck.checking')} size={14} />
                </InputAdornment>
            )
        }
        return (
            <InputAdornment position="end">
                <Tooltip title={getPortCheckTooltip(status, value)}>
                    <span>
                        <IconButton
                            aria-label={t('appStorePage.install.portCheck.check')}
                            disabled={status === 'checking' || isPortSuggestionPending}
                            edge="end"
                            onClick={() => void handlePortCheck(key, value)}
                            size="small"
                        >
                            {status === 'checking' ? <CircularProgress size={14} /> : <PortCheckIcon status={status} />}
                        </IconButton>
                    </span>
                </Tooltip>
            </InputAdornment>
        )
    }

    function openFavoritesDialog() {
        refreshContentViewport()
        setIsFavoritesOpen(true)
    }

    function openAppDetail(app: AppStoreApp, source: DetailDialogSource) {
        refreshContentViewport()
        setDetailDialogSource(source)
        setSelectedApp(app)
    }

    useEffect(() => {
        const nextKeyword = searchParams.get('keyword') ?? ''
        if (nextKeyword === searchValue) {
            return
        }

        setSearchValue(nextKeyword)
    }, [searchParams])

    useEffect(() => {
        const pendingOpenAppKey = directOpenAppKey || quickAppKey

        if (!pendingOpenAppKey || selectedApp) {
            return
        }

        const matchedApp = apps.find((app) => (app.key ?? '').toLowerCase() === pendingOpenAppKey)
        if (!matchedApp) {
            return
        }

        openAppDetail(matchedApp, 'catalog')

        if (directOpenAppKey) {
            navigate(`${location.pathname}${location.search}`, { replace: true, state: null })
            return
        }

        const nextParams = new URLSearchParams(searchParams)
        nextParams.delete('app')
        nextParams.delete('keyword')
        setSearchParams(nextParams, { replace: true })
    }, [apps, directOpenAppKey, location.pathname, location.search, navigate, quickAppKey, searchParams, selectedApp, setSearchParams])

    // Reopen whatever the operator had on screen before navigating away.
    useEffect(() => {
        if (sessionSettledRef.current) {
            return
        }

        const stored = appStoreSessionRef.current
        if (!stored) {
            sessionSettledRef.current = true
            return
        }

        // An explicit deep link is a fresh instruction and wins over the remembered surface.
        if (quickAppKey || directOpenAppKey) {
            sessionSettledRef.current = true
            return
        }

        // Wait for the catalog: the remembered app is restored by key, not by a stale snapshot.
        if (!apps.length) {
            return
        }

        sessionSettledRef.current = true
        const matchedApp = apps.find((app) => app.app_origin === stored.appOrigin && (app.key ?? '').toLowerCase() === stored.appKey.toLowerCase())
        if (!matchedApp) {
            return
        }

        if (stored.isInstallMode) {
            skipInstallSeedRef.current = true
        }
        openAppDetail(matchedApp, 'catalog')
        setIsInstallMode(stored.isInstallMode)
        setInstallName(stored.installName)
        const distribution = getAppStoreInstallDistributions(matchedApp).find(({ dist }) => dist === stored.selectedDist)
            ?? getPreferredAppStoreInstallDistribution(matchedApp)
        setSelectedDist(distribution.dist)
        setSelectedVersion(distribution.versions.includes(stored.selectedVersion)
            ? stored.selectedVersion : getDefaultAppStoreInstallVersion(distribution.versions))
        setInstallSettings(stored.installSettings)
        setSelectedInstallProfile(stored.selectedInstallProfile)
        setProfileInstallSettings(stored.profileInstallSettings)
        setWildcardDomain(stored.wildcardDomain)
        setIsDomainEnabled(stored.isDomainEnabled)
        setCustomDomains(stored.customDomains)
    }, [apps, directOpenAppKey, quickAppKey])

    useEffect(() => {
        if (!selectedApp?.key) {
            // Only clear after the initial decision, otherwise mounting the page would wipe the very
            // state it is about to restore.
            if (sessionSettledRef.current) {
                writeAppStoreSessionState(null)
            }
            return
        }

        writeAppStoreSessionState({
            appKey: selectedApp.key,
            appOrigin: selectedApp.app_origin,
            isInstallMode,
            installName,
            selectedDist,
            selectedVersion,
            installSettings,
            selectedInstallProfile,
            profileInstallSettings,
            wildcardDomain,
            isDomainEnabled,
            customDomains,
        })
    }, [selectedApp, isInstallMode, installName, selectedDist, selectedVersion, installSettings, selectedInstallProfile, profileInstallSettings, wildcardDomain, isDomainEnabled, customDomains])

    useEffect(() => {
        if (!(contentScopeContainer instanceof HTMLElement) || (!selectedApp && !isFavoritesOpen)) {
            return
        }

        const preventBackgroundScroll = (event: Event) => {
            if (!(event.target instanceof Element)) {
                return
            }

            if (event.target.closest('.MuiDialog-paper')) {
                return
            }

            event.preventDefault()
        }

        contentScopeContainer.addEventListener('wheel', preventBackgroundScroll, { passive: false, capture: true })
        contentScopeContainer.addEventListener('touchmove', preventBackgroundScroll, { passive: false, capture: true })

        return () => {
            contentScopeContainer.removeEventListener('wheel', preventBackgroundScroll, { capture: true })
            contentScopeContainer.removeEventListener('touchmove', preventBackgroundScroll, { capture: true })
        }
    }, [contentScopeContainer, isFavoritesOpen, selectedApp])

    // Resolve the hostnames shown in the access step on its own: the generated recommendation is
    // already a complete host, and waiting for a blur leaves the row looking unchecked.
    useEffect(() => {
        if (!isInstallMode || !selectedApp || installStep !== 1) return
        const pending = domainCheckTargets.filter(
            (host) => !domainCheck[host] && !domainCheckBusy.includes(host) && !describeDomainFormatError(host),
        )
        if (pending.length === 0) return
        const timer = window.setTimeout(() => {
            setDomainCheckBusy((current) => [...new Set([...current, ...pending])])
            void checkDomains(pending, domainExpectedHost)
                .then((result) => setDomainCheck((current) => ({ ...current, ...result })))
                .catch(() => undefined)
                .finally(() => setDomainCheckBusy((current) => current.filter((item) => !pending.includes(item))))
        }, 600)
        return () => window.clearTimeout(timer)
    }, [installStep, isInstallMode, selectedApp, domainCheckTargets, domainExpectedHost, domainCheck, domainCheckBusy])


    /** Manual check from the row; bypasses the cached answer for that hostname only. */
    const checkSingleDomain = (rawDomain: string) => {
        const target = normalizeCustomDomain(rawDomain)
        if (!target || domainCheckBusy.includes(target) || describeDomainFormatError(target)) return
        setDomainCheckBusy((current) => (current.includes(target) ? current : [...current, target]))
        void checkDomains([target], domainExpectedHost, { fresh: true })
            .then((result) => setDomainCheck((current) => ({ ...current, ...result })))
            .catch(() => undefined)
            .finally(() => setDomainCheckBusy((current) => current.filter((item) => item !== target)))
    }

    // Resolution state is an icon inside the hostname input; hover shows the reason, click re-checks.
    const domainStatusOf = (rawValue: string) => {
        const host = normalizeCustomDomain(rawValue)
        if (!host) return 'unchecked'
        const result = domainCheck[host]
        const formatError = describeDomainFormatError(host)
        if (allDomainHosts.filter((value) => value === host).length > 1) return 'duplicate'
        if (formatError) return 'invalid'
        if (domainCheckBusy.includes(host)) return 'checking'
        return result?.status ?? 'unchecked'
    }
    const allDomainHosts = (() => {
        const list: string[] = []
        for (const entry of Object.values(serviceDomains)) {
            if (entry.platformHost !== null) list.push(normalizeCustomDomain(entry.platformHost))
            for (const value of entry.customs) list.push(normalizeCustomDomain(value))
        }
        return list.filter(Boolean)
    })()
    const renderDomainStatus = (rawValue: string) => {
        const host = normalizeCustomDomain(rawValue)
        if (!host) return null
        const result = domainCheck[host]
        const formatError = describeDomainFormatError(host)
        const duplicatedHost = allDomainHosts.filter((value) => value === host).length > 1
        const status = duplicatedHost
            ? 'duplicate'
            : formatError
                ? 'invalid'
                : domainCheckBusy.includes(host)
                    ? 'checking'
                    : result?.status ?? 'unchecked'
        return <DomainCheckIndicator status={status} messageKey={duplicatedHost ? 'duplicate' : formatError ?? status}
            onCheck={() => checkSingleDomain(rawValue)} />
    }

    // An open port is checked as soon as it has a value; the icon turns green without a click.
    useEffect(() => {
        if (!isInstallMode || installStep !== 1) return
        for (const [groupId, group] of Object.entries(serviceDomains)) {
            if (!group.open) continue
            const value = (group.port ?? '').trim()
            if (!/^\d+$/.test(value)) continue
            const key = `access-table:${groupId}`
            const status = portCheckStates[key]
            if (status === 'checking' || status === 'available' || status === 'occupied') continue
            const protocol = selectedPorts?.find((item) => item.id === groupId)?.protocol
            void handlePortCheck(key, value, protocol === 'udp' ? 'udp' : 'tcp')
        }
    }, [isInstallMode, installStep, serviceDomains, portCheckStates, selectedApp])

    // A port the platform picked can be taken by someone else later (for example while this row sat
    // closed). Silently swap it for another free one; ports typed by hand are never replaced.
    useEffect(() => {
        if (!isInstallMode || installStep !== 1) return
        for (const [groupId, entry] of Object.entries(serviceDomains)) {
            if (!entry.open) continue
            const value = (entry.port ?? '').trim()
            if (!value) continue
            if (autoSuggestedPortsRef.current[groupId] !== value) continue
            if (portCheckStates[`access-table:${groupId}`] !== 'occupied') continue
            delete autoSuggestedPortsRef.current[groupId]
            const latest = serviceDomainsRef.current
            const target = latest[groupId]
            if (!target?.open) continue
            serviceDomainsRef.current = { ...latest, [groupId]: { ...target, port: '' } }
            setPortCheckStates((current) => {
                const cleared = { ...current }
                delete cleared[`access-table:${groupId}`]
                return cleared
            })
            setServiceDomains((current) => {
                const currentTarget = current[groupId]
                if (!currentTarget) return current
                return { ...current, [groupId]: { ...currentTarget, port: '' } }
            })
            markAccessPortPending([groupId], true)
            void suggestAccessPort(groupId).finally(() => markAccessPortPending([groupId], false))
        }
    }, [isInstallMode, installStep, serviceDomains, portCheckStates])


    async function handleInstallSubmit() {
        if (!installSelectionValid || installPreparationPending || imageCheckFailed) return
        if (!selectedApp) {
            return
        }
        if (!registryAuthValid) {
            setInstallError(t('appStorePage.install.registryAuth.required'))
            setInstallStep(0)
            return
        }
        if (selectedApp.app_origin !== 'local' && areAppStoreAssetsUnavailable) {
            setInstallError(t('appStorePage.feedback.assetsUnavailable'))
            return
        }

        // Empty ports and hosts only become an error once the operator asked to install.
        setInstallSubmitAttempted(true)

        // Every access group must end up reachable: a valid published port or a usable domain.
        const accessGroups = activeAccess
            ? activeAccess
            : [{ id: selectedApp.key ?? 'app', service: selectedApp.key ?? 'app', container_port: 0, protocol: 'tcp' as const, public: true }]
        const activeDomainEntries = Object.entries(serviceDomains).filter(([id]) => accessGroups.some((group) => group.id === id))
        const seenPorts = new Map<string, string>()
        const seenHosts = new Map<string, string>()
        for (const group of accessGroups) {
            const entry = serviceDomains[group.id]
            if (!entry) continue
            const port = (entry.port ?? '').trim()
            const hosts = [entry.platformHost ?? '', ...entry.customs].map((value) => normalizeCustomDomain(value)).filter(Boolean)
            if (entry.open) {
                if (!port) {
                    setInstallError(t('appStorePage.install.portCheck.required'))
                    portInputRefs.current[group.id]?.focus()
                    return
                }
                if (!/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
                    setInstallError(t('appStorePage.install.portCheck.invalid'))
                    portInputRefs.current[group.id]?.focus()
                    return
                }
                const portKey = `${Number(port)}/${group.protocol}`
                if (seenPorts.has(portKey)) {
                    setInstallError(t('appStorePage.install.portCheck.duplicate'))
                    portInputRefs.current[group.id]?.focus()
                    return
                }
                seenPorts.set(portKey, group.id)
                if (portCheckStates[`access-table:${group.id}`] === 'occupied') {
                    setInstallError(t('appStorePage.install.portCheck.occupied', { port }))
                    return
                }
            }
            if (group.requireDomain && hosts.length === 0) {
                setInstallError(t('appStorePage.install.feedback.domainRequired'))
                return
            }
            // An unpublished port without a domain is a valid choice: the app is then only
            // reachable from the container network, and the operator can publish or bind later.
            for (const host of hosts) {
                const formatError = describeDomainFormatError(host)
                if (formatError) {
                    setInstallError(t(`appStorePage.install.domainCheck.${formatError}`))
                    return
                }
                if (seenHosts.has(host)) {
                    setInstallError(t('appStorePage.install.domainCheck.duplicate'))
                    return
                }
                seenHosts.set(host, group.id)
                if (domainCheck[host]?.status === 'conflict') {
                    setInstallError(t('appStorePage.install.domainCheck.conflict'))
                    return
                }
            }
        }


        const normalizedAppId = normalizeInstallName(installName)
        setInstallFieldErrors({})

        if (!normalizedAppId) {
            const message = t('appStorePage.install.validation.appIdRequired')
            setInstallFieldErrors({ appId: message })
            setInstallError(message)
            appIdInputRef.current?.focus()
            return
        }

        if (!isInstallNameValid(normalizedAppId)) {
            const message = t('appStorePage.install.validation.appId')
            setInstallFieldErrors({ appId: message })
            setInstallError(message)
            appIdInputRef.current?.focus()
            return
        }

        // Local rules first: a malformed or duplicated hostname never reaches the resolver, so it
        // stops the install here with the reason spelled out in the row and in the error line.
        const seenDomains = new Set<string>()
        for (const [, entry] of activeDomainEntries) {
            const hosts = [normalizeCustomDomain(entry.platformHost ?? ''), ...entry.customs.map(normalizeCustomDomain)]
            for (const domain of hosts) {
                if (!domain) continue
                const reason = describeDomainFormatError(domain)
                if (reason) {
                    const message = `${domain} — ${t(`appStorePage.install.domainCheck.${reason}`)}`
                    setInstallFieldErrors({ customDomain: message })
                    setInstallError(message)
                    return
                }
                if (seenDomains.has(domain)) {
                    const message = `${domain} — ${t('appStorePage.install.domainCheck.duplicate')}`
                    setInstallFieldErrors({ customDomain: message })
                    setInstallError(message)
                    return
                }
                seenDomains.add(domain)
            }
        }

        // Then resolve once more. A hostname another app already uses is the only hard stop; the
        // other answers are advisory and only ask for confirmation.
        if (domainCheckTargets.length > 0) {
            try {
                const fresh = await checkDomains(domainCheckTargets, domainExpectedHost, { fresh: true })
                setDomainCheck(fresh)
                const conflict = Object.values(fresh).find((item) => item.status === 'conflict')
                if (conflict) {
                    const message = `${conflict.domain} — ${t('appStorePage.install.domainCheck.conflict')}`
                    setInstallFieldErrors({ customDomain: message })
                    setInstallError(message)
                    return
                }
                const abnormal = Object.values(fresh).filter(
                    (item) => item.status === 'not_found' || item.status === 'wrong_target' || item.status === 'proxied',
                )
                if (abnormal.length > 0 && !domainWarningAcceptedRef.current) {
                    setDomainWarningDomains(abnormal.map((item) => ({ domain: item.domain, status: item.status })))
                    return
                }
            } catch {
                // The check is advisory: never block the install because it is unavailable.
            }
        }

        // Re-verify right before installing: host ports and DNS may have changed since the last check.
        const pendingHosts = [...seenHosts.keys()]
        for (const group of accessGroups) {
            const entry = serviceDomains[group.id]
            if (!entry?.open) continue
            const port = Number((entry.port ?? '').trim())
            if (!Number.isInteger(port)) continue
            try {
                const result = await checkPortAvailability(port, group.protocol === 'udp' ? 'udp' : 'tcp')
                setPortCheckStates((current) => ({ ...current, [`access-table:${group.id}`]: result.available ? 'available' : 'occupied' }))
                if (!result.available) {
                    setInstallError(t('appStorePage.install.portCheck.occupied', { port }))
                    portInputRefs.current[group.id]?.focus()
                    return
                }
            } catch {
                setPortCheckStates((current) => ({ ...current, [`access-table:${group.id}`]: 'failed' }))
            }
        }
        if (pendingHosts.length > 0) {
            try {
                const fresh = await checkDomains(pendingHosts, domainExpectedHost, { fresh: true })
                setDomainCheck((current) => ({ ...current, ...fresh }))
                const conflict = Object.values(fresh).find((item) => item.status === 'conflict')
                if (conflict) {
                    setInstallError(`${conflict.domain} — ${t('appStorePage.install.domainCheck.conflict')}`)
                    return
                }
            } catch {
                // DNS checks are advisory; never block an install because they are unavailable.
            }
        }

        const duplicatePortPair = activeDomainEntries.find(([gid, entry]) => (
            entry.open && (entry.port ?? '').trim() !== ''
            && activeDomainEntries.some(([other, o]) => other !== gid && o.open && (o.port ?? '').trim() === (entry.port ?? '').trim())
        ))
        if (duplicatePortPair) {
            setInstallError(t('appStorePage.install.portCheck.duplicate'))
            return
        }

        const portsValidationMessage = getInstallPortsValidationMessage(effectiveInstallSettings, t, selectedInstallProfile)
        if (portsValidationMessage) {
            setInstallFieldErrors({ settings: { [portsValidationMessage.key]: portsValidationMessage.message } })
            setInstallError(portsValidationMessage.message)
            installSettingInputRefs.current[portsValidationMessage.key]?.focus()
            return
        }

        const v3ExternalDatabaseSelections = getV3ExternalDatabaseSelections()
        if (!v3ExternalDatabaseSelections) return

        if (isExternalDatabaseProfile) {
            const databaseErrors = getExternalDatabaseValidationErrors(effectiveInstallSettings, displayedProfileInstallSettings.map(([key]) => key))
            if (Object.keys(databaseErrors).length > 0) {
                setInstallFieldErrors({ settings: databaseErrors })
                setInstallError(Object.values(databaseErrors)[0] ?? null)
                installSettingInputRefs.current[Object.keys(databaseErrors)[0]]?.focus()
                return
            }
            if (!selectedInstallProfile || testedDatabaseConnectionSignature !== getDatabaseConnectionSignature(selectedInstallProfile, effectiveInstallSettings, displayedProfileInstallSettings.map(([key]) => key))) {
                setInstallError(t('appStorePage.install.databaseConnection.testRequired'))
                return
            }
        }

        setIsSubmittingInstall(true)
        setInstallError(null)

        try {
            const domainNames: string[] = []
            if (selectedApp.is_web_app) {
                for (const [, entry] of activeDomainEntries) {
                    if (entry.platformHost) {
                        const host = normalizeCustomDomain(entry.platformHost)
                        if (!domainNames.includes(host)) domainNames.push(host)
                    }
                    for (const raw of entry.customs) {
                        const domain = normalizeCustomDomain(raw)
                        if (domain && !domainNames.includes(domain)) domainNames.push(domain)
                    }
                }
            }
            const proxyEnabled = Boolean(selectedServiceInstall || selectedApp.is_web_app) && hasBindableAccess && domainNames.length > 0
            if (domainNames.length === 0 && selectedApp.is_web_app && hasBindableAccess) {
                domainNames.push(currentHostname)
            }

            const installPortGroups: InstallPortGroup[] = (activeAccess ?? []).map((group) => {
                const entry = serviceDomains[group.id]
                const groupDomains: string[] = []
                if (entry?.platformHost) {
                    const host = normalizeCustomDomain(entry.platformHost)
                    if (host && !groupDomains.includes(host)) groupDomains.push(host)
                }
                for (const raw of entry?.customs ?? []) {
                    const domain = normalizeCustomDomain(raw)
                    if (domain && !groupDomains.includes(domain)) groupDomains.push(domain)
                }
                const parsedPort = entry?.open && entry.port ? Number(entry.port) : null
                const mappedPort = parsedPort && Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535
                    ? parsedPort
                    : null
                return {
                    id: group.id,
                    public: mappedPort !== null,
                    mapped_port: mappedPort,
                    domains: groupDomains,
                    primary_domain: groupDomains[0] ?? null,
                }
            })

            const installResult = await installApp(
                selectedApp,
                normalizedAppId,
                selectedDist,
                selectedVersion,
                selectedServiceInstall,
                effectiveInstallSettings,
                domainNames,
                proxyEnabled,
                selectedInstallProfile ?? null,
                installPortGroups,
                requiresImageAuth ? { username: registryUsername.trim(), password: registryPassword } : null,
                Object.keys(v3ExternalDatabaseSelections).length > 0 ? v3ExternalDatabaseSelections : null,
            )
            setSelectedApp(null)
            setIsInstallMode(false)
            const nextSearchParams = new URLSearchParams()
            if (installResult?.app_id) {
                nextSearchParams.set('trackedAppId', installResult.app_id)
            }
            if (installResult?.tracking_id) {
                nextSearchParams.set('trackingId', installResult.tracking_id)
            }
            navigate(nextSearchParams.size > 0 ? `/myapps?${nextSearchParams.toString()}` : '/myapps', { replace: true })
        } catch (submitError) {
            let message = submitError instanceof Error ? submitError.message : t('appStorePage.install.feedback.error')
            const errorCode = submitError instanceof Error ? (submitError as InstallError).code : undefined
            let localized = false
            if (errorCode === 'DOMAIN_REQUIRED'
                || /A domain is required for this service port/i.test(message)) {
                message = t('appStorePage.install.feedback.domainRequired')
                setInstallStep(1)
                localized = true
            }
            if (errorCode === 'PACKAGE_UNSUPPORTED' || /Unsupported services package or installation settings\.?/i.test(message)) {
                message = t('appStorePage.install.feedback.packageUnsupported')
                localized = true
            }
            if ((isExternalDatabaseProfile || hasExternalDatabaseSelection) && /Unable to connect to the specified database\.?/i.test(message)) {
                message = t('appStorePage.install.databaseConnection.failed')
                localized = true
            }
            if ((isExternalDatabaseProfile || hasExternalDatabaseSelection) && /The connected database version is not supported by this application version\.?/i.test(message)) {
                message = t('appStorePage.install.databaseConnection.versionUnsupported')
                localized = true
            }
            if (errorCode === 'REGISTRY_CREDENTIALS_REQUIRED' || /Registry Credentials Required|requires a registry username and password/i.test(message)) {
                message = t('appStorePage.install.registryAuth.required')
                setInstallFieldErrors({ registryAuth: message })
                setInstallStep(0)
                localized = true
            }
            // Detect port conflict error from backend and show i18n-friendly message
            const portMatch = message.match(/Port\s+(\d+)\s+is already in use/i)
            if (portMatch) {
                const conflictedPort = portMatch[1]
                message = t('appStorePage.install.feedback.portConflict', { port: conflictedPort })
                localized = true
                const matchedSettingKey = Object.entries(effectiveInstallSettings).find(([, value]) => value.trim() === conflictedPort)?.[0]
                if (matchedSettingKey) {
                    setInstallFieldErrors({ settings: { [matchedSettingKey]: message } })
                    installSettingInputRefs.current[matchedSettingKey]?.focus()
                }
            }
            if (!localized && /[A-Za-z]{3}/.test(message) && [...message].every((char) => {
                const code = char.charCodeAt(0)
                return code === 9 || code === 10 || code === 13 || (code >= 32 && code <= 126)
            })) {
                console.warn('Install failed:', message)
                message = t('appStorePage.install.feedback.error')
            }
            setInstallToastRevision((currentValue) => currentValue + 1)
            setInstallError(message)
        } finally {
            setIsSubmittingInstall(false)
        }
    }

    async function handleImagePrewarm() {
        if (!selectedApp || !selectedApp.key || !selectedVersion || requiresImageAuth || isSubmittingPrewarm || isPrewarmActive || installPreparationPending || imageCheckFailed) return
        setIsSubmittingPrewarm(true)
        try {
            const task = await requestJson<ImagePrewarmTask>('/api/apps/images/prewarm', {
                method: 'POST',
                body: JSON.stringify({ app_name: selectedApp.key, version: selectedVersion, dist: selectedDist, origin: installOrigin, refresh: isPrewarmReady }),
            })
            setPrewarmQueueState(task.queue_state)
        } catch (error) {
            setInstallError(localizedPrewarmError(error))
        } finally {
            setIsSubmittingPrewarm(false)
        }
    }

    function requestImagePrewarm() {
        if (!prewarmStatus || requiresImageAuth || isSubmittingPrewarm || isPrewarmActive || installPreparationPending || imageCheckFailed) return
        if (prewarmQueueState === 'cancelled' && !isPrewarmReady) {
            setPrewarmResumeOpen(true)
        } else {
            void handleImagePrewarm()
        }
    }

    /** The prewarm endpoint answers in English; its code is what the console localizes. */
    function localizedPrewarmError(error: unknown) {
        const code = (error as { code?: string } | null)?.code ?? ''
        const message = error instanceof Error ? error.message : ''
        if (code === 'Prewarm Queue Full' || /prewarm queue is full/i.test(message)) {
            return t('appStorePage.install.prewarm.queueFull')
        }
        if (code === 'Invalid Prewarm Request' || /application name and version are required/i.test(message)) {
            return t('appStorePage.install.prewarm.invalidRequest')
        }
        return message || t('appStorePage.install.prewarm.enqueueFailed')
    }

    function handleCloseModal() {
        const shouldRestoreFavorites = detailDialogSource === 'favorites'

        setSelectedApp(null)
        setPrewarmResumeOpen(false)
        setIsInstallMode(false)
        setInstallError(null)
        setInstallSubmitAttempted(false)
        setInstallFieldErrors({})
        setDetailDialogSource('catalog')

        if (shouldRestoreFavorites) {
            openFavoritesDialog()
        }
    }

    function handleCatalogClick(subCategory: AppStoreCatalogItem, mainCategory?: AppStoreCatalogItem) {
        setSelectedMainCatalogKey(mainCategory?.key ?? 'all')
        setSelectedSubCatalogKey(subCategory.key ?? 'all')
        handleCloseModal()
    }

    function handleInstallSourceChange(source: InstallSourceKey) {
        if (lockedInstallSource || hideInstallSourceSelector) {
            return
        }

        const nextParams = new URLSearchParams(searchParams)
        if (source === 'marketplace') {
            nextParams.delete('source')
        } else {
            nextParams.set('source', source)
        }

        setSearchParams(nextParams, { replace: true })
        setSelectedApp(null)
        setIsInstallMode(false)
    }

    function clearComposeFeedback() {
        setInstallError(null)
        setInstallFeedback(null)
    }

    function updateComposeEnvRow(id: string, field: 'key' | 'value', value: string) {
        clearComposeFeedback()
        setComposeFieldErrors((currentValue) => ({ ...currentValue, env: undefined }))
        setComposeEnvRows((currentValue) => currentValue.map((row) => (row.id === id ? { ...row, [field]: value } : row)))
    }

    function addComposeEnvRow() {
        clearComposeFeedback()
        setComposeEnvExpanded(true)
        setComposeEnvRows((currentValue) => [...currentValue, { id: `env-${Date.now()}-${currentValue.length}`, key: '', value: '' }])
    }

    function removeComposeEnvRow(id: string) {
        clearComposeFeedback()
        setComposeEnvRows((currentValue) => {
            const nextRows = currentValue.filter((row) => row.id !== id)
            return nextRows.length > 0 ? nextRows : [{ id: 'env-1', key: '', value: '' }]
        })
    }

    function updateComposeMountRow(id: string, field: 'path' | 'content', value: string) {
        clearComposeFeedback()
        setComposeFieldErrors((currentValue) => ({ ...currentValue, mountPath: undefined }))
        setComposeMountRows((currentValue) => currentValue.map((row) => (row.id === id ? { ...row, [field]: value } : row)))
    }

    function addComposeMountRow() {
        clearComposeFeedback()
        const nextId = `mount-${Date.now()}-${composeMountRows.length}`
        setComposeMountExpanded(true)
        setComposeMountRows((currentValue) => [...currentValue, { id: nextId, path: '', content: '' }])
        setSelectedComposeMountId(nextId)
    }

    function removeComposeMountRow(id: string) {
        clearComposeFeedback()
        setComposeMountRows((currentValue) => {
            const nextRows = currentValue.filter((row) => row.id !== id)
            return nextRows.length > 0 ? nextRows : [{ id: 'mount-1', path: '', content: '' }]
        })
    }

    function resetComposeToSample() {
        clearComposeFeedback()
        setComposeFieldErrors((currentValue) => ({ ...currentValue, composeContent: undefined }))
        setComposeContent(DEFAULT_COMPOSE_TEMPLATE)
    }

    async function handleComposeFileSelected(file: File | null) {
        if (!file) {
            return
        }

        const text = await file.text()
        clearComposeFeedback()
        setComposeFieldErrors((currentValue) => ({ ...currentValue, composeContent: undefined }))
        setComposeContent(text)
    }

    async function handleComposeEnvFileSelected(file: File | null) {
        if (!file) {
            return
        }

        const text = await file.text()
        const rows = text
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter((line) => line && !line.startsWith('#'))
            .map((line, index) => {
                const separatorIndex = line.indexOf('=')
                return {
                    id: `env-import-${Date.now()}-${index}`,
                    key: separatorIndex >= 0 ? line.slice(0, separatorIndex).trim() : line,
                    value: separatorIndex >= 0 ? line.slice(separatorIndex + 1) : '',
                }
            })

        clearComposeFeedback()
        setComposeEnvExpanded(true)
        setComposeFieldErrors((currentValue) => ({ ...currentValue, env: undefined }))
        setComposeEnvRows(rows.length > 0 ? rows : [{ id: 'env-1', key: '', value: '' }])
    }

    async function handleComposeMountFilesSelected(files: FileList | null) {
        if (!files || files.length === 0) {
            return
        }

        const importedRows = await Promise.all(
            Array.from(files).map(async (file, index) => ({
                id: `mount-import-${Date.now()}-${index}`,
                path: normalizeMountPath(file.name),
                content: await file.text(),
            })),
        )

        clearComposeFeedback()
        setComposeMountExpanded(true)
        setComposeFieldErrors((currentValue) => ({ ...currentValue, mountPath: undefined }))
        setComposeMountRows((currentValue) => {
            const preservedRows = currentValue.filter((row) => row.path.trim() || row.content.trim())
            return [...preservedRows, ...importedRows]
        })
        if (importedRows[0]) {
            setSelectedComposeMountId(importedRows[0].id)
        }
    }

    async function handleComposeInstall() {
        const nextErrors: { appId?: string; composeContent?: string; domain?: string; env?: string; mountPath?: string } = {}
        const normalizedComposeAppId = normalizeInstallName(composeAppId)
        const normalizedComposeDomain = normalizeCustomDomain(composeDomain)
        const envRows = composeEnvRows.filter((row) => row.key.trim() || row.value.trim())
        const mountRows = composeMountRows
            .map((row) => ({ ...row, path: normalizeMountPath(row.path) }))
            .filter((row) => row.path || row.content.trim())

        if (!normalizedComposeAppId) {
            nextErrors.appId = t('appStorePage.sources.compose.workspace.appIdRequired')
        } else if (!isInstallNameValid(normalizedComposeAppId)) {
            nextErrors.appId = t('appStorePage.install.validation.appId')
        }

        if (!composeContent.trim()) {
            nextErrors.composeContent = t('appStorePage.sources.compose.workspace.composeRequired')
        }

        if (normalizedComposeDomain && !isValidCustomDomain(normalizedComposeDomain)) {
            nextErrors.domain = t('appStorePage.install.validation.customDomainFormat')
        }

        if (envRows.some((row) => row.value.trim() && !row.key.trim())) {
            nextErrors.env = t('appStorePage.sources.compose.workspace.envKeyRequired')
        }

        if (mountRows.some((row) => row.content.trim() && !row.path)) {
            nextErrors.mountPath = t('appStorePage.sources.compose.workspace.mountPathRequired')
        } else if (mountRows.some((row) => row.path && !isValidMountPath(row.path))) {
            nextErrors.mountPath = t('appStorePage.sources.compose.workspace.mountPathInvalid')
        } else {
            const uniqueMountPaths = new Set<string>()
            for (const row of mountRows) {
                if (!row.path) {
                    continue
                }
                if (uniqueMountPaths.has(row.path)) {
                    nextErrors.mountPath = t('appStorePage.sources.compose.workspace.mountPathDuplicate')
                    break
                }
                uniqueMountPaths.add(row.path)
            }
        }

        setComposeAppId(normalizedComposeAppId || composeAppId)
        setComposeDomain(normalizedComposeDomain)
        setComposeMountRows((currentValue) => currentValue.map((row) => ({ ...row, path: normalizeMountPath(row.path) })))
        setComposeFieldErrors(nextErrors)
        clearComposeFeedback()

        if (Object.keys(nextErrors).length > 0) {
            setInstallError(Object.values(nextErrors)[0] ?? null)
            return
        }

        setIsSubmittingCompose(true)
        try {
            const installResult = await installComposeApp({
                app_id: normalizedComposeAppId,
                compose_content: composeContent,
                env: envRows.map((row) => ({ key: row.key.trim(), value: row.value })),
                mounts: mountRows.map((row) => ({ path: row.path, content: row.content })),
                ...(normalizedComposeDomain ? { domain: normalizedComposeDomain } : {}),
            })
            const nextSearchParams = new URLSearchParams()
            if (installResult?.app_id) {
                nextSearchParams.set('trackedAppId', installResult.app_id)
            }
            if (installResult?.tracking_id) {
                nextSearchParams.set('trackingId', installResult.tracking_id)
            }
            navigate(nextSearchParams.size > 0 ? `/myapps?${nextSearchParams.toString()}` : '/myapps', { replace: true })
        } catch (submitError) {
            setInstallError(submitError instanceof Error ? submitError.message : t('appStorePage.sources.compose.workspace.installFailedTitle'))
        } finally {
            setIsSubmittingCompose(false)
        }
    }

    function handleSearchChange(value: string) {
        setSearchValue(value)
    }

    useEffect(() => {
        const currentStatus = appStoreSyncStatus?.status
        if (!currentStatus) {
            return
        }

        const previousStatus = previousSyncStatusRef.current
        previousSyncStatusRef.current = currentStatus

        if (currentStatus === 'running') {
            if (!isRefreshingStore) {
                setIsRefreshingStore(true)
            }
            return
        }

        if (previousStatus === 'running') {
            setIsRefreshingStore(false)
            void Promise.all([
                refetch(),
                refetchCatalogs(),
                refetchFavorites(),
                refetchAppStoreState(),
            ])
                .then(([, , , stateResult]) => {
                    const feedback = getAppStoreSyncFeedback(stateResult.data?.syncStatus, stateResult.isError)
                    setRefreshFeedback({
                        severity: feedback.severity,
                        message: t(feedback.messageKey),
                    })
                })
                .catch(() => {
                    setRefreshFeedback({
                        severity: 'error',
                        message: t('appStorePage.states.errorTitle'),
                    })
                })
            return
        }

        if (isRefreshingStore) {
            setIsRefreshingStore(false)
        }
    }, [appStoreSyncStatus?.status, isRefreshingStore, refetch, refetchAppStoreState, refetchCatalogs, refetchFavorites, t])

    async function handleLocalRefresh() {
        setIsLocalRefreshing(true)
        try {
            const report = await requestJson<{
                official: { loaded: Record<string, number>; errors: Array<{ error: string }> }
                custom: { loaded: number; skipped: number; errors: Array<{ app: string; error: string }> }
            }>('/api/appstore/reload', {
                method: 'POST',
            })
            await Promise.all([
                refetch(),
                refetchAppStoreState(),
                refetchCatalogs(),
                refetchFavorites(),
                refetchAppStoreSyncStatus(),
            ])
            const refreshErrors = [
                ...report.official.errors.map((item) => `platform: ${item.error}`),
                ...report.custom.errors.map((item) => `${item.app}: ${item.error}`),
            ]
            if (refreshErrors.length > 0) {
                setRefreshFeedback({
                    severity: 'error',
                    message: `Platform zh=${report.official.loaded.zh ?? 0}, en=${report.official.loaded.en ?? 0}; ${report.custom.loaded} custom loaded, ${report.custom.skipped} skipped: ${refreshErrors.join('; ')}`,
                })
            }
        } catch (refreshError) {
            setRefreshFeedback({
                severity: 'error',
                message: refreshError instanceof Error ? refreshError.message : 'Failed to refresh local apps',
            })
        } finally {
            setIsLocalRefreshing(false)
        }
    }

    async function handleRefreshStore() {
        if (effectiveIsSyncRunning) {
            setInstallError(t('appStorePage.actions.syncAlreadyRunning'))
            return
        }

        // Check if a sync is already running
        try {
            const statusResp = await requestJson<{ status: string }>('/api/appstore/sync/status')
            if (statusResp.status === 'running') {
                setInstallError(t('appStorePage.actions.syncAlreadyRunning'))
                return
            }
        } catch {
            // proceed even if status check fails
        }

        refreshContentViewport()
        setRefreshConfirmOpen(true)
    }

    async function executeRefreshStore() {
        setRefreshConfirmOpen(false)
        setIsRefreshingStore(true)
        setRefreshFeedback(null)

        try {
            const syncResult = await requestJson<{ status: string; message?: string }>('/api/appstore/sync', {
                method: 'POST',
            })

            if (syncResult.status !== 'accepted' && syncResult.status !== 'already_running') {
                throw new Error(syncResult.message || t('appStorePage.states.errorTitle'))
            }
            await Promise.all([
                refetchAppStoreSyncStatus(),
                refetchAppStoreState(),
            ])
        } catch (refreshError) {
            setIsRefreshingStore(false)
            setInstallError(refreshError instanceof Error ? refreshError.message : t('appStorePage.states.errorTitle'))
        }
    }

    async function handleToggleFavorite(appKey: string | undefined, options?: { closeDetail?: boolean }) {
        if (!appKey) {
            return
        }

        const normalizedKey = appKey.toLowerCase()
        if (favoriteSet.has(normalizedKey)) {
            await requestJson<ProductAuthFavoritesResponse>(`/api/auth/favorites/${normalizedKey}`, { method: 'DELETE' })
        } else {
            await requestJson<ProductAuthFavoritesResponse>('/api/auth/favorites', {
                method: 'POST',
                body: JSON.stringify({ app_key: normalizedKey }),
            })
        }

        await refetchFavorites()

        if (options?.closeDetail) {
            const shouldRestoreFavorites = detailDialogSource === 'favorites'

            setSelectedApp(null)
            setIsInstallMode(false)
            setInstallError(null)
            setDetailDialogSource('catalog')

            if (shouldRestoreFavorites) {
                openFavoritesDialog()
            }
        }
    }

    // Keep severity and message stable during Snackbar exit animation to prevent flash
    const installToastActive = Boolean(installFeedback) || Boolean(installError)
    if (installToastActive) {
        lastInstallSeverityRef.current = installError ? 'error' : installFeedback!.severity
        lastInstallMessageRef.current = installError ?? installFeedback?.message ?? ''
    }
    const installToastSeverity = installToastActive ? (installError ? 'error' : installFeedback!.severity) : lastInstallSeverityRef.current
    const installToastMessage = installToastActive ? (installError ?? installFeedback?.message ?? '') : lastInstallMessageRef.current

    const refreshToastActive = Boolean(refreshFeedback)
    if (refreshToastActive) {
        lastRefreshSeverityRef.current = refreshFeedback!.severity
        lastRefreshMessageRef.current = refreshFeedback!.message
    }
    const refreshToastSeverity = refreshToastActive ? refreshFeedback!.severity : lastRefreshSeverityRef.current
    const refreshToastMessage = refreshToastActive ? refreshFeedback!.message : lastRefreshMessageRef.current

    return (
        <>
            <Box
                sx={{
                    height: 'calc(100vh - 120px)',
                    position: 'relative',
                    mx: { xs: -1, md: -3 },
                    my: { xs: -1.25, md: -2.25 },
                    px: { xs: 2, md: 3 },
                    py: { xs: 1.25, md: 1.5 },
                    backgroundColor: palette.pageBg,
                    color: palette.text,
                    overflow: 'hidden',
                    '& .MuiCard-root': {
                        background: `${palette.panelBg} !important`,
                        borderColor: `${palette.borderStrong} !important`,
                        color: `${palette.text} !important`,
                    },
                    '& .MuiPaper-root:not(.MuiAlert-root)': {
                        backgroundColor: `${palette.panelBg} !important`,
                        color: `${palette.text} !important`,
                    },
                    '& .MuiOutlinedInput-root': {
                        backgroundColor: `${palette.panelBg} !important`,
                        color: `${palette.text} !important`,
                    },
                    '& .MuiOutlinedInput-notchedOutline': {
                        borderColor: `${palette.border} !important`,
                    },
                    '& .MuiInputLabel-root, & .MuiInputBase-input, & .MuiSelect-select': {
                        color: `${palette.text} !important`,
                    },
                    '& .MuiInputBase-input::placeholder': {
                        color: `${palette.placeholderText} !important`,
                        opacity: '1 !important',
                    },
                    '& .MuiMenuItem-root': {
                        color: `${palette.text} !important`,
                    },
                    '& .MuiTypography-root': {
                        color: palette.text,
                    },
                    '& .MuiLink-root': {
                        color: '#1976d2 !important',
                        textDecoration: 'underline !important',
                        textUnderlineOffset: '2px',
                    },
                    '& .MuiAlert-root': {
                        color: `${palette.text} !important`,
                    },
                }}
            >
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, width: '100%', height: '100%', minHeight: 0 }}>
                    {showPageHero || !hideInstallSourceSelector ? (
                        <Box
                            sx={{
                                flexShrink: 0,
                                display: 'grid',
                                gap: 1,
                            }}
                        >
                            {showPageHero ? (
                                <PageDescriptionHeader
                                    title={pageHeroTitle}
                                    description={pageHeroDescription}
                                    titleColor={palette.text}
                                    descriptionColor={palette.subtleText}
                                    sx={{ mt: 0, pt: pageHeroTitle ? 0.5 : 0, mb: 0.5 }}
                                />
                            ) : null}
                            {!hideInstallSourceSelector ? (
                                <Box
                                    sx={{
                                        display: 'grid',
                                        gap: 1,
                                        gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' },
                                    }}
                                >
                                    {installSourceOptions.map((option) => {
                                        const active = option.key === selectedInstallSource
                                        return (
                                            <Button
                                                key={option.key}
                                                onClick={() => {
                                                    handleInstallSourceChange(option.key)
                                                }}
                                                variant="outlined"
                                                sx={{
                                                    alignItems: 'flex-start',
                                                    justifyContent: 'flex-start',
                                                    textAlign: 'left',
                                                    textTransform: 'none',
                                                    borderRadius: '2px',
                                                    minHeight: 88,
                                                    px: 1.5,
                                                    py: 1.25,
                                                    borderColor: active ? palette.accent : palette.border,
                                                    backgroundColor: active ? palette.accentSoft : palette.panelBg,
                                                    color: palette.text,
                                                    '&:hover': {
                                                        borderColor: active ? palette.accent : palette.borderStrong,
                                                        backgroundColor: active ? palette.accentSoft : palette.panelSoft,
                                                    },
                                                }}
                                            >
                                                <Box>
                                                    <Typography sx={{ fontSize: 15, fontWeight: 600, lineHeight: 1.35, color: palette.text }}>
                                                        {option.label}
                                                    </Typography>
                                                    <Typography sx={{ mt: 0.5, fontSize: 13.5, lineHeight: 1.55, color: palette.subtleText }}>
                                                        {option.description}
                                                    </Typography>
                                                </Box>
                                            </Button>
                                        )
                                    })}
                                </Box>
                            ) : null}
                        </Box>
                    ) : null}

                    {selectedInstallSource === 'marketplace' ? (
                        <Box
                            sx={{
                                flexShrink: 0,
                                display: 'grid',
                                gap: 2.25,
                                py: 0,
                                pr: { md: '18px' },
                                backgroundColor: palette.panelBg,
                                boxShadow: 'none',
                            }}
                        >
                            <PageDescriptionHeader
                                title={t('nav.appStore.label')}
                                description={t('appStorePage.hero.description')}
                                titleColor={palette.text}
                                descriptionColor={palette.subtleText}
                                sx={{ mb: 0.75 }}
                                actions={(
                                    <PageHeaderActionGroup>
                                        <PageHeaderActionButton
                                            ariaLabel={t('aiAssistant.askAi')}
                                            darkMode={isDarkMode}
                                            label={t('aiAssistant.askAi')}
                                            onClick={() => setAiDrawerOpen(true)}
                                        >
                                            <Sparkles size={16} />
                                        </PageHeaderActionButton>
                                        <PageHeaderActionButton
                                            ariaLabel={favoriteListAriaLabel}
                                            darkMode={isDarkMode}
                                            label={t('appStorePage.actions.favoriteList', { count: favoriteApps.length }).replace(/\s*\(\d+\)$/, '')}
                                            onClick={() => {
                                                openFavoritesDialog()
                                            }}
                                            sx={{
                                                '& .MuiBadge-badge': {
                                                    backgroundColor: palette.danger,
                                                    color: palette.accentContrast,
                                                    minWidth: 13,
                                                    height: 13,
                                                    padding: '0 3px',
                                                    fontSize: 8,
                                                    lineHeight: 1,
                                                    transform: 'translate(42%, -42%) scale(0.92)',
                                                    transformOrigin: '100% 0%',
                                                },
                                            }}
                                        >
                                            <Badge
                                                badgeContent={favoriteApps.length}
                                                color="error"
                                                max={99}
                                                overlap="circular"
                                                anchorOrigin={{ vertical: 'top', horizontal: 'right' }}
                                            >
                                                <FavoriteIcon />
                                            </Badge>
                                        </PageHeaderActionButton>
                                        <PageHeaderActionButton
                                            darkMode={isDarkMode}
                                            disabled={isLocalRefreshing}
                                            label={isLocalRefreshing ? t('appStorePage.actions.localRefreshing') : t('appStorePage.actions.localRefresh')}
                                            onClick={() => {
                                                void handleLocalRefresh()
                                            }}
                                        >
                                            {isLocalRefreshing ? <CircularProgress size={16} color="inherit" /> : <RefreshIcon />}
                                        </PageHeaderActionButton>
                                        <PageHeaderActionButton
                                            darkMode={isDarkMode}
                                            label={syncStatusTitle}
                                            onClick={() => {
                                                void handleRefreshStore()
                                            }}
                                        >
                                            {effectiveIsSyncRunning ? <CircularProgress size={16} color="inherit" /> : <SyncIcon />}
                                        </PageHeaderActionButton>
                                    </PageHeaderActionGroup>
                                )}
                            />
                            {appStoreNotice ? (
                                <SurfaceNoticeAlert
                                    severity={appStoreNotice.severity}
                                    title={t(appStoreNotice.titleKey)}
                                    detail={appStoreNoticeContent}
                                    action={appStoreNoticeAction}
                                    darkMode={isDarkMode}
                                />
                            ) : null}
                            <Box
                                sx={{
                                    flexShrink: 0,
                                    display: 'grid',
                                    gap: 2.25,
                                    gridTemplateColumns: {
                                        xs: '1fr',
                                        md: 'repeat(2, minmax(0, 1fr))',
                                        xl: 'repeat(4, minmax(0, 1fr))',
                                    },
                                    alignItems: 'stretch',
                                }}
                            >
                                <TextField
                                    select
                                    size="small"
                                    value={selectedMainCatalogKey}
                                    onChange={(event) => {
                                        setSelectedMainCatalogKey(event.target.value)
                                    }}
                                    sx={{
                                        gridColumn: { md: 'span 1', xl: 'span 1' },
                                        '& .MuiOutlinedInput-root': {
                                            borderRadius: '4px',
                                            backgroundColor: palette.panelBg,
                                            minHeight: 42,
                                        },
                                        '& .MuiSelect-select': appStoreControlTextSx,
                                    }}
                                    slotProps={{
                                        select: {
                                            MenuProps: {
                                                slotProps: {
                                                    paper: {
                                                        sx: {
                                                            borderRadius: 0,
                                                            mt: 0.5,
                                                            '& .MuiMenuItem-root': appStoreMenuItemSx,
                                                        },
                                                    },
                                                },
                                            },
                                        },
                                    }}
                                >
                                    {mainCategories.map((category) => (
                                        <MenuItem key={category.key} value={category.key}>
                                            {formatCatalogOptionLabel(category)}
                                        </MenuItem>
                                    ))}
                                </TextField>
                                <TextField
                                    select
                                    size="small"
                                    value={selectedSubCatalogKey}
                                    onChange={(event) => {
                                        setSelectedSubCatalogKey(event.target.value)
                                    }}
                                    sx={{
                                        gridColumn: { md: 'span 1', xl: 'span 1' },
                                        '& .MuiOutlinedInput-root': {
                                            borderRadius: '4px',
                                            backgroundColor: palette.panelBg,
                                            minHeight: 42,
                                        },
                                        '& .MuiSelect-select': appStoreControlTextSx,
                                    }}
                                    slotProps={{
                                        select: {
                                            MenuProps: {
                                                slotProps: {
                                                    paper: {
                                                        sx: {
                                                            borderRadius: 0,
                                                            mt: 0.5,
                                                            '& .MuiMenuItem-root': appStoreMenuItemSx,
                                                        },
                                                    },
                                                },
                                            },
                                        },
                                    }}
                                >
                                    {subCategories.map((category) => (
                                        <MenuItem key={category.key} value={category.key}>
                                            {formatCatalogOptionLabel(category, { hideCount: category.key === 'all' })}
                                        </MenuItem>
                                    ))}
                                </TextField>
                                <Box
                                    sx={{
                                        gridColumn: { xs: '1 / -1', md: '1 / -1', xl: 'span 2' },
                                        display: 'flex',
                                        alignItems: 'center',
                                        justifyContent: 'flex-start',
                                        justifySelf: 'stretch',
                                        width: '100%',
                                        minWidth: 0,
                                        gap: 0.5,
                                        minHeight: 42,
                                    }}
                                >
                                    <TextField
                                        size="small"
                                        value={searchValue}
                                        onChange={(event) => {
                                            handleSearchChange(event.target.value)
                                        }}
                                        placeholder={t('appStorePage.filters.searchPlaceholder')}
                                        sx={{
                                            width: '100%',
                                            maxWidth: '100%',
                                            flex: '1 1 auto',
                                            minWidth: 0,
                                            '& .MuiOutlinedInput-root': {
                                                borderRadius: '4px',
                                                backgroundColor: palette.panelBg,
                                                minHeight: 42,
                                                border: `1px solid ${palette.border}`,
                                                boxShadow: '0 1px 2px rgba(15, 23, 42, 0.04)',
                                            },
                                            '& .MuiInputBase-input': appStoreControlTextSx,
                                            '& .MuiInputBase-input::placeholder': {
                                                fontSize: 14,
                                                fontWeight: 400,
                                                color: '#94a3b8',
                                                opacity: 1,
                                            },
                                        }}
                                    />
                                </Box>
                            </Box>
                        </Box>
                    ) : selectedInstallSource === 'compose' ? (
                        <Box sx={{ flex: '1 1 auto', minHeight: 0, overflow: 'hidden', px: { xs: 0, md: 0.25 } }}>
                            <Box
                                sx={{
                                    display: 'grid',
                                    gridTemplateRows: 'auto auto minmax(0, 1fr)',
                                    gap: 1,
                                    height: '100%',
                                    minHeight: 0,
                                }}
                            >
                                <PageDescriptionHeader
                                    title={t('appStorePage.sources.compose.heroTitle')}
                                    description={t('appStorePage.sources.compose.heroDescription')}
                                    titleColor={palette.text}
                                    descriptionColor={palette.subtleText}
                                    sx={{ mt: 0, mb: 0.25 }}
                                    actions={hideInstallSourceSelector ? (
                                        <Button
                                            color="inherit"
                                            onClick={() => {
                                                navigate('/applications/deploy')
                                            }}
                                            size="small"
                                            className="app-shell-page-pill"
                                            sx={{ px: 1.5 }}
                                        >
                                            {t('appStorePage.sources.compose.backAction')}
                                        </Button>
                                    ) : undefined}
                                />

                                <Box
                                    sx={{
                                        display: 'grid',
                                        gap: 1,
                                        gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1fr) minmax(220px, 280px) auto auto' },
                                        alignItems: 'start',
                                        borderRadius: '2px',
                                        border: `1px solid ${palette.border}`,
                                        backgroundColor: palette.panelBg,
                                        p: 1.1,
                                        flexShrink: 0,
                                    }}
                                >
                                    <TextField
                                        fullWidth
                                        label={t('appStorePage.sources.compose.workspace.appIdLabel')}
                                        placeholder={t('appStorePage.sources.compose.workspace.appIdPlaceholder')}
                                        value={composeAppId}
                                        onChange={(event) => {
                                            clearComposeFeedback()
                                            setComposeFieldErrors((currentValue) => ({ ...currentValue, appId: undefined }))
                                            setComposeAppId(event.target.value)
                                        }}
                                        error={Boolean(composeFieldErrors.appId)}
                                        helperText={composeFieldErrors.appId}
                                    />
                                    <TextField
                                        fullWidth
                                        label={t('appStorePage.sources.compose.workspace.domainLabel')}
                                        placeholder={t('appStorePage.sources.compose.workspace.domainPlaceholder')}
                                        value={composeDomain}
                                        onChange={(event) => {
                                            clearComposeFeedback()
                                            setComposeFieldErrors((currentValue) => ({ ...currentValue, domain: undefined }))
                                            setComposeDomain(event.target.value)
                                        }}
                                        error={Boolean(composeFieldErrors.domain)}
                                        helperText={composeFieldErrors.domain || ' '}
                                    />
                                    <Box sx={{ display: 'grid', gap: 0.75, justifyContent: 'end' }}>
                                        <Button
                                            onClick={() => composeFileInputRef.current?.click()}
                                            variant="outlined"
                                            sx={{ minHeight: 44, borderRadius: '2px', textTransform: 'none', fontWeight: 700, whiteSpace: 'nowrap' }}
                                        >
                                            {composeContent.trim() ? t('appStorePage.sources.compose.workspace.replaceUpload') : t('appStorePage.sources.compose.workspace.upload')}
                                        </Button>
                                    </Box>
                                    <Box sx={{ display: 'grid', gap: 0.75, justifyContent: 'end' }}>
                                        <Button
                                            onClick={() => void handleComposeInstall()}
                                            variant="contained"
                                            disabled={isSubmittingCompose}
                                            sx={{ minHeight: 44, borderRadius: '2px', textTransform: 'none', boxShadow: 'none', fontWeight: 800, whiteSpace: 'nowrap' }}
                                        >
                                            {isSubmittingCompose ? t('appStorePage.sources.compose.workspace.installing') : t('appStorePage.sources.compose.workspace.install')}
                                        </Button>
                                    </Box>
                                </Box>

                                <Box
                                    sx={{
                                        display: 'grid',
                                        gap: 1.5,
                                        gridTemplateColumns: { xs: '1fr', xl: 'minmax(0, 1.6fr) minmax(360px, 0.84fr)' },
                                        height: '100%',
                                        minHeight: 0,
                                        alignItems: 'stretch',
                                    }}
                                >
                                    <Box
                                        sx={{
                                            minHeight: 0,
                                            display: 'grid',
                                            gridTemplateRows: 'auto minmax(0, 1fr) auto',
                                            borderRadius: '2px',
                                            border: `1px solid ${composeFieldErrors.composeContent ? palette.danger : palette.border}`,
                                            backgroundColor: palette.panelBg,
                                            overflow: 'hidden',
                                        }}
                                    >
                                        <Box
                                            sx={{
                                                display: 'flex',
                                                justifyContent: 'space-between',
                                                alignItems: 'center',
                                                gap: 1,
                                                px: { xs: 1.25, md: 1.5 },
                                                py: 1,
                                                borderBottom: `1px solid ${palette.border}`,
                                                backgroundColor: palette.panelBg,
                                            }}
                                        >
                                            <Typography sx={{ fontSize: 16, fontWeight: 800, color: palette.text }}>
                                                {t('appStorePage.sources.compose.workspace.composeTitle')}
                                            </Typography>
                                            <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                                                <input
                                                    ref={composeFileInputRef}
                                                    type="file"
                                                    accept=".yml,.yaml,text/yaml,text/x-yaml,application/x-yaml"
                                                    hidden
                                                    onChange={(event) => {
                                                        void handleComposeFileSelected(event.target.files?.[0] ?? null)
                                                        event.target.value = ''
                                                    }}
                                                />
                                                <Button onClick={resetComposeToSample} variant="outlined" sx={{ minHeight: 36, borderRadius: '2px', textTransform: 'none', fontWeight: 700 }}>
                                                    {t('appStorePage.sources.compose.workspace.useSample')}
                                                </Button>
                                            </Box>
                                        </Box>

                                        <Box
                                            sx={{
                                                minHeight: 0,
                                                backgroundColor: '#f8fbff',
                                                '& .cm-editor': {
                                                    height: '100%',
                                                    fontSize: 13.5,
                                                },
                                                '& .cm-scroller': {
                                                    overflow: 'auto',
                                                    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace',
                                                },
                                            }}
                                        >
                                            <CodeMirror
                                                value={composeContent}
                                                height="100%"
                                                extensions={[yamlLanguage()]}
                                                onChange={(value) => {
                                                    clearComposeFeedback()
                                                    setComposeFieldErrors((currentValue) => ({ ...currentValue, composeContent: undefined }))
                                                    setComposeContent(value)
                                                }}
                                                basicSetup={{
                                                    lineNumbers: true,
                                                    foldGutter: true,
                                                    highlightActiveLine: true,
                                                    highlightActiveLineGutter: true,
                                                }}
                                            />
                                        </Box>

                                        <Box sx={{ px: { xs: 1.25, md: 1.5 }, py: 0.85, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.panelBg }}>
                                            <Typography sx={{ fontSize: 12.5, lineHeight: 1.6, color: composeFieldErrors.composeContent ? palette.danger : palette.subtleText }}>
                                                {composeFieldErrors.composeContent ?? t('appStorePage.sources.compose.workspace.composeHelper')}
                                            </Typography>
                                        </Box>
                                    </Box>

                                    <Box sx={{ minHeight: 0, display: 'grid', gap: 1.5, gridTemplateRows: 'minmax(0, 1fr) minmax(0, 1fr) auto' }}>
                                        <Box
                                            sx={{
                                                minHeight: 0,
                                                display: 'grid',
                                                gridTemplateRows: 'auto minmax(0, 1fr)',
                                                borderRadius: '2px',
                                                border: `1px solid ${palette.border}`,
                                                backgroundColor: palette.panelBg,
                                                overflow: 'hidden',
                                            }}
                                        >
                                            <Button
                                                onClick={() => setComposeEnvExpanded((currentValue) => !currentValue)}
                                                color="inherit"
                                                sx={{ width: '100%', justifyContent: 'space-between', alignItems: 'center', textTransform: 'none', px: 1.4, py: 1.05, borderRadius: 0 }}
                                            >
                                                <Typography sx={{ fontSize: 15, fontWeight: 800, color: palette.text }}>
                                                    {t('appStorePage.sources.compose.workspace.envTitle')}
                                                </Typography>
                                                <Typography sx={{ fontSize: 20, lineHeight: 1, fontWeight: 500, color: palette.subtleText }}>
                                                    {composeEnvExpanded ? '−' : '+'}
                                                </Typography>
                                            </Button>

                                            {composeEnvExpanded ? (
                                                <Box sx={{ minHeight: 0, display: 'grid', gridTemplateRows: 'auto minmax(0, 1fr) auto', gap: 1.25, px: { xs: 1.25, md: 1.5 }, pb: { xs: 1.25, md: 1.5 }, borderTop: `1px solid ${palette.border}` }}>
                                                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', pt: 1.25 }}>
                                                        <input
                                                            ref={composeEnvFileInputRef}
                                                            type="file"
                                                            accept=".env,text/plain"
                                                            hidden
                                                            onChange={(event) => {
                                                                void handleComposeEnvFileSelected(event.target.files?.[0] ?? null)
                                                                event.target.value = ''
                                                            }}
                                                        />
                                                        <Button onClick={addComposeEnvRow} variant="outlined" sx={{ borderRadius: '2px', textTransform: 'none', fontWeight: 700 }}>
                                                            {t('appStorePage.sources.compose.workspace.addEnv')}
                                                        </Button>
                                                        <Button onClick={() => composeEnvFileInputRef.current?.click()} variant="outlined" sx={{ borderRadius: '2px', textTransform: 'none', fontWeight: 700 }}>
                                                            {t('appStorePage.sources.compose.workspace.uploadEnv')}
                                                        </Button>
                                                    </Box>

                                                    <Box sx={{ minHeight: 0, overflowY: 'auto', pr: 0.25, display: 'grid', gap: 1 }}>
                                                        {composeEnvRows.map((row, index) => (
                                                            <Box
                                                                key={row.id}
                                                                sx={{
                                                                    display: 'grid',
                                                                    gap: 1,
                                                                    p: 1.2,
                                                                    borderRadius: '2px',
                                                                    border: `1px solid ${palette.border}`,
                                                                    backgroundColor: palette.panelBg,
                                                                    gridTemplateColumns: { xs: '1fr', xl: 'minmax(0, 0.92fr) minmax(0, 1.08fr) auto' },
                                                                    alignItems: 'start',
                                                                }}
                                                            >
                                                                <TextField fullWidth label={t('appStorePage.sources.compose.workspace.envKeyLabel')} value={row.key} onChange={(event) => updateComposeEnvRow(row.id, 'key', event.target.value)} />
                                                                <TextField fullWidth label={t('appStorePage.sources.compose.workspace.envValueLabel')} value={row.value} onChange={(event) => updateComposeEnvRow(row.id, 'value', event.target.value)} />
                                                                <Button
                                                                    onClick={() => removeComposeEnvRow(row.id)}
                                                                    variant="text"
                                                                    color="inherit"
                                                                    disabled={composeEnvRows.length === 1 && index === 0 && !row.key && !row.value}
                                                                    sx={{ minHeight: 40, alignSelf: { xs: 'flex-end', xl: 'center' }, textTransform: 'none', fontWeight: 700 }}
                                                                >
                                                                    {t('appStorePage.sources.compose.workspace.removeEnv')}
                                                                </Button>
                                                            </Box>
                                                        ))}
                                                    </Box>
                                                    {composeFieldErrors.env ? <Typography sx={{ fontSize: 13, lineHeight: 1.65, color: palette.danger }}>{composeFieldErrors.env}</Typography> : null}
                                                </Box>
                                            ) : null}
                                        </Box>

                                        <Box
                                            sx={{
                                                minHeight: 0,
                                                display: 'grid',
                                                gridTemplateRows: 'auto minmax(0, 1fr)',
                                                borderRadius: '2px',
                                                border: `1px solid ${palette.border}`,
                                                backgroundColor: palette.panelBg,
                                                overflow: 'hidden',
                                            }}
                                        >
                                            <Button
                                                onClick={() => setComposeMountExpanded((currentValue) => !currentValue)}
                                                color="inherit"
                                                sx={{ width: '100%', justifyContent: 'space-between', alignItems: 'center', textTransform: 'none', px: 1.4, py: 1.05, borderRadius: 0 }}
                                            >
                                                <Typography sx={{ fontSize: 15, fontWeight: 800, color: palette.text }}>
                                                    {t('appStorePage.sources.compose.workspace.mountTitle')}
                                                </Typography>
                                                <Typography sx={{ fontSize: 20, lineHeight: 1, fontWeight: 500, color: palette.subtleText }}>
                                                    {composeMountExpanded ? '−' : '+'}
                                                </Typography>
                                            </Button>

                                            {composeMountExpanded ? (
                                                <Box sx={{ minHeight: 0, display: 'grid', gridTemplateRows: 'auto minmax(0, 1fr)', gap: 1.25, px: { xs: 1.25, md: 1.5 }, pb: { xs: 1.25, md: 1.5 }, borderTop: `1px solid ${palette.border}` }}>
                                                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', pt: 1.25 }}>
                                                        <input
                                                            ref={composeMountFileInputRef}
                                                            type="file"
                                                            hidden
                                                            multiple
                                                            onChange={(event) => {
                                                                void handleComposeMountFilesSelected(event.target.files)
                                                                event.target.value = ''
                                                            }}
                                                        />
                                                        <Button onClick={addComposeMountRow} variant="outlined" sx={{ borderRadius: '2px', textTransform: 'none', fontWeight: 700 }}>
                                                            {t('appStorePage.sources.compose.workspace.addMount')}
                                                        </Button>
                                                        <Button onClick={() => composeMountFileInputRef.current?.click()} variant="outlined" sx={{ borderRadius: '2px', textTransform: 'none', fontWeight: 700 }}>
                                                            {t('appStorePage.sources.compose.workspace.uploadMountFiles')}
                                                        </Button>
                                                    </Box>

                                                    {selectedComposeMount ? (
                                                        <Box sx={{ minHeight: 0, display: 'grid', gap: 1.25, gridTemplateColumns: { xs: '1fr', lg: 'minmax(160px, 200px) minmax(0, 1fr)' } }}>
                                                            <Box sx={{ minHeight: 0, overflowY: 'auto', display: 'flex', flexDirection: 'column', alignItems: 'stretch', gap: 0.75, pr: 0.2 }}>
                                                                {composeMountRows.map((row, index) => {
                                                                    const label = row.path || `${t('appStorePage.sources.compose.workspace.mountUntitled')} ${index + 1}`
                                                                    const active = row.id === selectedComposeMount.id
                                                                    return (
                                                                        <Button
                                                                            key={row.id}
                                                                            onClick={() => setSelectedComposeMountId(row.id)}
                                                                            variant="text"
                                                                            sx={{ justifyContent: 'flex-start', textAlign: 'left', textTransform: 'none', p: 1.05, minHeight: 44, borderRadius: '2px', border: `1px solid ${active ? palette.accent : palette.border}`, backgroundColor: active ? palette.accentSoft : palette.panelBg, color: palette.text, flex: '0 0 auto' }}
                                                                        >
                                                                            <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: palette.text, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                                                                {label}
                                                                            </Typography>
                                                                        </Button>
                                                                    )
                                                                })}
                                                            </Box>

                                                            <Box sx={{ minHeight: 0, display: 'grid', gap: 1.1, gridTemplateRows: 'auto minmax(220px, 1fr)' }}>
                                                                <Box sx={{ display: 'grid', gap: 1, p: 1.15, borderRadius: '2px', border: `1px solid ${palette.border}`, backgroundColor: palette.panelBg }}>
                                                                    <TextField
                                                                        fullWidth
                                                                        label={t('appStorePage.sources.compose.workspace.mountPathLabel')}
                                                                        placeholder={t('appStorePage.sources.compose.workspace.mountPathPlaceholder')}
                                                                        value={selectedComposeMount.path}
                                                                        onChange={(event) => updateComposeMountRow(selectedComposeMount.id, 'path', event.target.value)}
                                                                        error={Boolean(composeFieldErrors.mountPath)}
                                                                        helperText={composeFieldErrors.mountPath ?? t('appStorePage.sources.compose.workspace.mountPathHelper')}
                                                                    />
                                                                    <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                                                                        <Button onClick={() => removeComposeMountRow(selectedComposeMount.id)} variant="text" color="inherit" disabled={composeMountRows.length === 1 && !selectedComposeMount.path && !selectedComposeMount.content} sx={{ textTransform: 'none', fontWeight: 700 }}>
                                                                            {t('appStorePage.sources.compose.workspace.removeMount')}
                                                                        </Button>
                                                                    </Box>
                                                                </Box>

                                                                <Box
                                                                    sx={{
                                                                        minHeight: 0,
                                                                        borderRadius: '2px',
                                                                        overflow: 'hidden',
                                                                        border: `1px solid ${palette.borderStrong}`,
                                                                        backgroundColor: '#f8fbff',
                                                                        '& .cm-editor': { height: '100%', fontSize: 13.5 },
                                                                        '& .cm-scroller': {
                                                                            overflow: 'auto',
                                                                            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace',
                                                                        },
                                                                    }}
                                                                >
                                                                    <CodeMirror
                                                                        value={selectedComposeMount.content}
                                                                        height="100%"
                                                                        onChange={(value) => updateComposeMountRow(selectedComposeMount.id, 'content', value)}
                                                                        basicSetup={{ lineNumbers: true, highlightActiveLine: true, highlightActiveLineGutter: true }}
                                                                    />
                                                                </Box>
                                                            </Box>
                                                        </Box>
                                                    ) : null}
                                                </Box>
                                            ) : null}
                                        </Box>

                                        {installError ? <Typography sx={{ px: 0.5, fontSize: 13, lineHeight: 1.65, color: palette.danger }}>{installError}</Typography> : null}
                                    </Box>
                                </Box>
                            </Box>
                        </Box>
                    ) : null}

                    {selectedInstallSource === 'marketplace' ? (
                        <Box sx={{ flex: '1 1 auto', minHeight: 0, overflowY: 'auto', overflowX: 'hidden', pr: 0.5 }}>
                            <Stack spacing={1.5} sx={{ pb: 0.5 }}>
                                {/* ── Related Recommendations ── */}
                                {relatedApps.length > 0 && !deferredSearchValue && selectedMainCatalogKey === 'all' && selectedSubCatalogKey === 'all' ? (
                                    <>
                                        <Box
                                            sx={{ display: 'flex', alignItems: 'center', minHeight: 28, cursor: 'pointer' }}
                                            onClick={() => setIsRelatedSectionCollapsed((v) => !v)}
                                        >
                                            <Typography sx={{ fontSize: 15, fontWeight: 600, color: '#111827', lineHeight: 1.35 }}>
                                                {t('appStorePage.results.relatedSectionTitle')}
                                            </Typography>
                                            <SvgIcon viewBox="0 0 24 24" sx={{ ml: 'auto', fontSize: 18, color: palette.subtleText, transition: 'transform 0.2s', transform: isRelatedSectionCollapsed ? 'rotate(-90deg)' : 'rotate(0deg)' }}>
                                                <path d="M7.41 8.59 12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41Z" />
                                            </SvgIcon>
                                        </Box>
                                        {!isRelatedSectionCollapsed ? (
                                            <Box
                                                sx={{
                                                    display: 'grid',
                                                    gap: 2.25,
                                                    gridTemplateColumns: {
                                                        xs: '1fr',
                                                        md: 'repeat(2, minmax(0, 1fr))',
                                                        xl: 'repeat(4, minmax(0, 1fr))',
                                                    },
                                                }}
                                            >
                                                {relatedApps.map((app) => (
                                                    <UnifiedAppCard
                                                        key={getAppStoreCardKey(app)}
                                                        darkMode={isDarkMode}
                                                        onClick={() => {
                                                            openAppDetail(app, 'catalog')
                                                        }}
                                                        title={app.trademark ?? app.key ?? t('appStorePage.card.summaryFallback')}
                                                        description={app.summary || app.overview || t('appStorePage.card.summaryFallback')}
                                                        media={<AppLogo app={app} locale={resolvedLocale} />}
                                                    />
                                                ))}
                                            </Box>
                                        ) : null}
                                    </>
                                ) : null}

                                {/* ── All Apps ── */}
                                <Box
                                    sx={{ display: 'flex', alignItems: 'center', minHeight: 28, cursor: 'pointer' }}
                                    onClick={() => setIsAllAppsSectionCollapsed((v) => !v)}
                                >
                                    <Typography sx={{ fontSize: 15, fontWeight: 600, color: '#111827', lineHeight: 1.35 }}>
                                        {resultsSectionTitle}
                                    </Typography>
                                    <SvgIcon viewBox="0 0 24 24" sx={{ ml: 'auto', fontSize: 18, color: palette.subtleText, transition: 'transform 0.2s', transform: isAllAppsSectionCollapsed ? 'rotate(-90deg)' : 'rotate(0deg)' }}>
                                        <path d="M7.41 8.59 12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41Z" />
                                    </SvgIcon>
                                </Box>

                                {!isAllAppsSectionCollapsed ? (
                                    <>
                                        {effectiveIsLoading ? (
                                            <SurfaceStateCard detail={t('appStorePage.states.loading')} loading darkMode={isDarkMode} />
                                        ) : null}

                                        {!effectiveIsLoading && error ? (
                                            <SurfaceNoticeAlert
                                                detail={t('appStorePage.states.errorDetail', { statusCode: error.statusCode ?? 'unknown' })}
                                                action={
                                                    <Button color="inherit" size="small" onClick={() => void refetch()}>
                                                        {t('appStorePage.states.retry')}
                                                    </Button>
                                                }
                                                severity="warning"
                                                title={t('appStorePage.states.errorTitle')}
                                                darkMode={isDarkMode}
                                            />
                                        ) : null}

                                        {!effectiveIsLoading && !error && filteredApps.length === 0 ? (
                                            <SurfaceStateCard detail={t('appStorePage.states.emptyDetail')} title={t('appStorePage.states.emptyTitle')} darkMode={isDarkMode} />
                                        ) : null}

                                        {!effectiveIsLoading && !error && filteredApps.length > 0 ? (
                                            <>
                                                <Box
                                                    sx={{
                                                        display: 'grid',
                                                        gap: 2.25,
                                                        gridTemplateColumns: {
                                                            xs: '1fr',
                                                            md: 'repeat(2, minmax(0, 1fr))',
                                                            xl: 'repeat(4, minmax(0, 1fr))',
                                                        },
                                                    }}
                                                >
                                                    {filteredApps.map((app) => {
                                                        const isDevApp = app.production === false
                                                        const isLocalApp = app.app_origin === 'local'
                                                        const isDevelopmentApp = app.app_origin === 'development'
                                                        return (
                                                            <UnifiedAppCard
                                                                key={getAppStoreCardKey(app)}
                                                                darkMode={isDarkMode}
                                                                onClick={() => {
                                                                    openAppDetail(app, 'catalog')
                                                                }}
                                                                title={app.trademark ?? app.key ?? t('appStorePage.card.summaryFallback')}
                                                                description={app.summary || app.overview || t('appStorePage.card.summaryFallback')}
                                                                media={<AppLogo app={app} locale={resolvedLocale} />}
                                                                actions={
                                                                    isLocalApp ? (
                                                                        <Chip
                                                                            label={t('appStorePage.results.customBadge')}
                                                                            size="small"
                                                                            sx={{
                                                                                height: 22,
                                                                                fontSize: 11,
                                                                                fontWeight: 600,
                                                                                borderRadius: '2px',
                                                                                backgroundColor: '#0f766e',
                                                                                color: '#fff',
                                                                                '& .MuiChip-label': { px: 0.75 },
                                                                            }}
                                                                        />
                                                                    ) : isDevelopmentApp ? (
                                                                        <Chip
                                                                            label={t('appStorePage.results.developmentBadge')}
                                                                            size="small"
                                                                            sx={{
                                                                                height: 22,
                                                                                fontSize: 11,
                                                                                fontWeight: 600,
                                                                                borderRadius: '2px',
                                                                                backgroundColor: '#0f766e',
                                                                                color: '#fff',
                                                                                '& .MuiChip-label': { px: 0.75 },
                                                                            }}
                                                                        />
                                                                    ) : isDevApp ? (
                                                                        <Chip
                                                                            label="TODO"
                                                                            size="small"
                                                                            sx={{
                                                                                height: 22,
                                                                                fontSize: 11,
                                                                                fontWeight: 600,
                                                                                borderRadius: '2px',
                                                                                backgroundColor: '#f59e0b',
                                                                                color: '#fff',
                                                                                '& .MuiChip-label': { px: 0.75 },
                                                                            }}
                                                                        />
                                                                    ) : undefined
                                                                }
                                                            />
                                                        )
                                                    })}
                                                </Box>
                                            </>
                                        ) : null}
                                    </>
                                ) : null}
                            </Stack>
                        </Box>
                    ) : null}
                </Box>

                <AppStoreScopedOverlay open={isFavoritesOpen} onClose={() => setIsFavoritesOpen(false)} scopeRect={contentViewportRect} maxWidth={832} preferredHeight={720} darkMode={isDarkMode}>
                    <DialogTitle sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.5, md: 1.75 }, flexShrink: 0, backgroundColor: palette.dialogBg }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5 }}>
                            <Typography sx={{ fontSize: 18, fontWeight: 600, lineHeight: 1.2, color: palette.text }}>
                                {t('appStorePage.actions.favoriteList', { count: favoriteApps.length })}
                            </Typography>
                            <IconButton
                                color="inherit"
                                onClick={() => {
                                    setIsFavoritesOpen(false)
                                }}
                                size="small"
                                sx={{
                                    width: 38,
                                    height: 38,
                                    color: palette.subtleText,
                                    borderRadius: '999px',
                                    backgroundColor: 'transparent',
                                    '&:hover': {
                                        backgroundColor: 'transparent',
                                        color: palette.text,
                                        opacity: 0.84,
                                    },
                                }}
                                title={t('appStorePage.actions.close')}
                            >
                                <CloseIcon />
                            </IconButton>
                        </Box>
                    </DialogTitle>
                    <DialogContent dividers sx={{ flex: 1, minHeight: 0, overflowY: 'auto', px: { xs: 2, md: 2.5 }, py: 2, backgroundColor: palette.dialogBg, '&.MuiDialogContent-dividers': { borderTopColor: palette.border, borderBottomColor: palette.border } }}>
                        {favoriteApps.length === 0 ? (
                            <SurfaceStateCard title={t('appStorePage.results.favoriteEmptyTitle')} detail={t('appStorePage.results.favoriteEmptyDetail')} darkMode={isDarkMode} />
                        ) : (
                            <Box
                                sx={{
                                    display: 'grid',
                                    gap: 2,
                                    gridTemplateColumns: {
                                        xs: '1fr',
                                        sm: 'repeat(2, minmax(0, 1fr))',
                                        md: 'repeat(3, minmax(0, 1fr))',
                                    },
                                }}
                            >
                                {favoriteApps.map((app) => (
                                    <Card
                                        key={`favorites-dialog-${app.key ?? app.trademark}`}
                                        elevation={0}
                                        onClick={() => {
                                            setIsFavoritesOpen(false)
                                            openAppDetail(app, 'favorites')
                                        }}
                                        sx={{
                                            border: `1px solid ${palette.border}`,
                                            borderRadius: '2px',
                                            background: isDarkMode ? 'linear-gradient(180deg, #162033 0%, #111827 100%)' : 'linear-gradient(180deg, #fffdf5 0%, #ffffff 100%)',
                                            boxShadow: isDarkMode ? '0 12px 28px rgba(2, 6, 23, 0.28)' : '0 2px 5px rgba(0, 0, 0, 0.08)',
                                            cursor: 'pointer',
                                            transition: 'background-color 120ms ease, box-shadow 120ms ease',
                                            '&:hover': {
                                                backgroundColor: isDarkMode ? palette.panelHover : 'rgb(245, 241, 224)',
                                                boxShadow: isDarkMode ? '0 12px 28px rgba(2, 6, 23, 0.32)' : '0 2px 5px rgba(0, 0, 0, 0.1)',
                                            },
                                        }}
                                    >
                                        <CardContent sx={{ p: '10px !important' }}>
                                            <Box sx={{ display: 'grid', gridTemplateColumns: '88px minmax(0, 1fr)', gap: 0, alignItems: 'center' }}>
                                                <Box sx={{ width: 88, minWidth: 88, px: '8px', boxSizing: 'border-box' }}>
                                                    <Box sx={{ width: 72, height: 72 }}>
                                                        <AppLogo app={app} locale={resolvedLocale} />
                                                    </Box>
                                                </Box>
                                                <Box sx={{ minWidth: 0, textAlign: 'left' }}>
                                                    <Typography sx={{ fontSize: 16, fontWeight: 600, lineHeight: 1.25, mb: 0.5, color: palette.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                                        {app.trademark ?? app.key}
                                                    </Typography>
                                                    <Typography sx={{ fontSize: 13.5, lineHeight: 1.45, height: 40, overflow: 'hidden', textOverflow: 'ellipsis', color: palette.subtleText, fontWeight: 400 }}>
                                                        {app.summary || app.overview || t('appStorePage.card.summaryFallback')}
                                                    </Typography>
                                                </Box>
                                            </Box>
                                        </CardContent>
                                    </Card>
                                ))}
                            </Box>
                        )}
                    </DialogContent>
                    <DialogActions sx={{ px: 2.5, py: 1.5, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.dialogBg }}>
                        <Button
                            color="inherit"
                            onClick={() => setIsFavoritesOpen(false)}
                            variant="contained"
                            sx={{
                                minWidth: 68,
                                backgroundColor: palette.actionBg,
                                color: palette.subtleText,
                                borderRadius: 0,
                                boxShadow: 'none',
                                '&:hover': { backgroundColor: palette.actionHover, boxShadow: 'none', color: palette.text },
                            }}
                        >
                            {t('appStorePage.actions.close')}
                        </Button>
                    </DialogActions>
                </AppStoreScopedOverlay>

                <AppStoreScopedOverlay
                    open={Boolean(selectedApp)}
                    onClose={prewarmResumeOpen ? () => setPrewarmResumeOpen(false) : handleCloseModal}
                    scopeRect={contentViewportRect}
                    maxWidth={840}
                    verticalPlacement="top"
                    darkMode={isDarkMode}
                >
                    {selectedApp ? (
                        <>
                            <DialogTitle sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.75, md: 2 }, flexShrink: 0, backgroundColor: palette.dialogBg }}>
                                <Box sx={{ display: 'grid', gridTemplateColumns: '72px minmax(0, 1fr) auto', gap: 1.5, alignItems: 'center' }}>
                                    <Box sx={{ width: 72, height: 72, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                                        <AppLogo app={selectedApp} locale={resolvedLocale} />
                                    </Box>
                                    <Box sx={{ minWidth: 0 }}>
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                                            <Typography sx={{ fontSize: { xs: 18, md: 20 }, fontWeight: 600, lineHeight: 1.2, color: palette.text }}>{selectedApp.trademark ?? selectedApp.key}</Typography>
                                            <Tooltip title="Documentation">
                                                <IconButton
                                                    component="a"
                                                    href={getDocumentationUrl(selectedApp, i18n.resolvedLanguage ?? i18n.language ?? 'en')}
                                                    rel="noreferrer"
                                                    size="small"
                                                    target="_blank"
                                                    sx={{ p: 0.5, color: palette.subtleText, border: `1px solid ${palette.border}`, borderRadius: '4px', '& svg': { fontSize: 18 } }}
                                                >
                                                    <DocumentationIcon />
                                                </IconButton>
                                            </Tooltip>
                                            <Tooltip title="GitHub">
                                                <IconButton
                                                    component="a"
                                                    href={getGitHubUrl(selectedApp)}
                                                    rel="noreferrer"
                                                    size="small"
                                                    target="_blank"
                                                    sx={{ p: 0.5, color: palette.text, border: `1px solid ${palette.border}`, borderRadius: '4px', '& svg': { fontSize: 18 } }}
                                                >
                                                    <GitHubMarkIcon />
                                                </IconButton>
                                            </Tooltip>
                                            {getWebsiteUrl(selectedApp) ? (
                                                <Tooltip title={(i18n.resolvedLanguage ?? i18n.language ?? 'en').toLowerCase().startsWith('zh') ? '官方网站' : 'Official website'}>
                                                    <IconButton
                                                        component="a"
                                                        href={getWebsiteUrl(selectedApp) ?? undefined}
                                                        rel="noreferrer"
                                                        size="small"
                                                        target="_blank"
                                                        sx={{ p: 0.5, color: palette.subtleText, border: `1px solid ${palette.border}`, borderRadius: '4px', '& svg': { fontSize: 18 } }}
                                                    >
                                                        <WebsiteIcon />
                                                    </IconButton>
                                                </Tooltip>
                                            ) : null}
                                        </Box>
                                        <Typography sx={{ mt: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                            {t('appStorePage.detail.versionLine', { version: getAppStoreVersionSummary(selectedApp) || '-' })}
                                        </Typography>
                                        <Typography sx={{ mt: 0.15, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                            {t('appStorePage.detail.requirementLine', {
                                                cpu: formatRequirement(selectedApp.vcpu),
                                                memory: formatRequirement(selectedApp.memory),
                                                storage: formatRequirement(selectedApp.storage),
                                            })}
                                        </Typography>
                                        {formatAppStoreUpdatedAt(selectedApp.updatedAt, resolvedLocale) ? (
                                            <Typography sx={{ mt: 0.15, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                                {t('appStorePage.detail.updatedAtLine', { time: formatAppStoreUpdatedAt(selectedApp.updatedAt, resolvedLocale) })}
                                            </Typography>
                                        ) : null}
                                        {selectedAppCategoryItems.length > 0 ? <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 0.5, mt: 0.15, color: 'primary.main', fontSize: 14 }}>
                                            <Typography component="span" sx={{ color: palette.subtleText, fontSize: 14, fontWeight: 400 }}>
                                                {t('appStorePage.detail.categoriesLabel')}
                                            </Typography>
                                            {selectedAppCategoryItems.map(({ mainCategory, subCategory, title }, index) => (
                                                <Box key={`${subCategory.key}-${index}`} sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                                                    <Link
                                                        component="button"
                                                        onClick={() => handleCatalogClick(subCategory, mainCategory)}
                                                        sx={{
                                                            color: palette.accent,
                                                            fontSize: 14,
                                                            fontWeight: 400,
                                                            textDecoration: 'none',
                                                            border: 0,
                                                            background: 'transparent',
                                                            cursor: 'pointer',
                                                            p: 0,
                                                        }}
                                                    >
                                                        {title}
                                                    </Link>
                                                    {index !== selectedAppCategoryItems.length - 1 ? <Typography color="text.secondary">|</Typography> : null}
                                                </Box>
                                            ))}
                                        </Box> : null}
                                    </Box>
                                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                        <IconButton
                                            onClick={() => void handleToggleFavorite(selectedApp.key, { closeDetail: false })}
                                            size="small"
                                            aria-label={favoriteSet.has((selectedApp.key ?? '').toLowerCase()) ? t('appStorePage.actions.unfavorite') : t('appStorePage.actions.favorite')}
                                            title={favoriteSet.has((selectedApp.key ?? '').toLowerCase()) ? t('appStorePage.actions.unfavorite') : t('appStorePage.actions.favorite')}
                                            sx={{
                                                width: 40,
                                                height: 40,
                                                alignSelf: 'center',
                                                color: favoriteSet.has((selectedApp.key ?? '').toLowerCase()) ? palette.accent : palette.subtleText,
                                                borderRadius: '999px',
                                                backgroundColor: 'transparent',
                                                transition: 'color 120ms ease, opacity 120ms ease',
                                                '&:hover': { color: palette.accent, backgroundColor: 'transparent', opacity: 0.84 },
                                            }}
                                        >
                                            <StarIcon filled={favoriteSet.has((selectedApp.key ?? '').toLowerCase())} />
                                        </IconButton>
                                        <IconButton
                                            onClick={handleCloseModal}
                                            size="small"
                                            aria-label={t('appStorePage.actions.close')}
                                            title={t('appStorePage.actions.close')}
                                            sx={{
                                                width: 40,
                                                height: 40,
                                                justifySelf: 'end',
                                                alignSelf: 'center',
                                                mr: -0.25,
                                                color: palette.subtleText,
                                                borderRadius: '999px',
                                                backgroundColor: 'transparent',
                                                transition: 'color 120ms ease, opacity 120ms ease',
                                                '&:hover': {
                                                    color: palette.text,
                                                    backgroundColor: 'transparent',
                                                    opacity: 0.84,
                                                },
                                            }}
                                        >
                                            <CloseIcon />
                                        </IconButton>
                                    </Box>
                                </Box>
                            </DialogTitle>
                            <Box sx={{ position: 'relative', display: 'flex', flex: 1, minHeight: 0 }} aria-busy={installPreparationPending}>
                                <DialogContent inert={installPreparationPending} dividers sx={{ px: 0, py: 0, flex: 1, overflowY: 'auto', backgroundColor: palette.dialogBg, pointerEvents: installPreparationPending ? 'none' : 'auto', '&.MuiDialogContent-dividers': { borderTopColor: palette.border, borderBottomColor: palette.border } }}>
                                    {!isInstallMode ? (
                                        <>
                                            <AppScreenshot
                                                alt={selectedApp.trademark ?? selectedApp.key ?? t('appStorePage.card.imageFallbackAlt')}
                                                app={selectedApp}
                                            />

                                            <Box sx={{ px: { xs: 2, md: 2.5 }, pt: 0.5, pb: 2.25 }}>
                                                <Typography sx={{ fontSize: 16, fontWeight: 700, mb: 0.9, color: palette.text }}>{t('appStorePage.detail.overviewTitle')}</Typography>
                                                <Typography sx={{ mb: 2.5, lineHeight: 1.75, fontSize: 14, color: palette.subtleText, fontWeight: 400 }}>
                                                    {selectedApp.overview || selectedApp.summary || t('appStorePage.card.summaryFallback')}
                                                </Typography>

                                                <Typography sx={{ fontSize: 16, fontWeight: 700, mb: 0.9, color: palette.text }}>{t('appStorePage.detail.descriptionTitle')}</Typography>
                                                <Typography sx={{ lineHeight: 1.75, whiteSpace: 'pre-wrap', fontSize: 14, color: palette.subtleText, fontWeight: 400 }}>
                                                    {selectedApp.description || selectedApp.overview || selectedApp.summary || t('appStorePage.card.summaryFallback')}
                                                </Typography>
                                            </Box>
                                        </>
                                    ) : (
                                        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25, px: { xs: 2, md: 2.5 }, py: 2 }}>
                                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                                                {(hasAccessStep
                                                    ? [t('appStorePage.install.steps.basic'), t('appStorePage.install.steps.access')]
                                                    : [t('appStorePage.install.steps.basic')]
                                                ).map((label, index) => (
                                                    <Box key={label} sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                                                        {index > 0 ? <Box sx={{ width: 32, height: '1px', backgroundColor: palette.borderStrong }} /> : null}
                                                        <Box
                                                            onClick={() => { if (index < installStep) setInstallStep(index) }}
                                                            sx={{ display: 'flex', alignItems: 'center', gap: 0.75, cursor: index < installStep ? 'pointer' : 'default' }}
                                                        >
                                                            <Box sx={{
                                                                width: 20, height: 20, borderRadius: '50%', display: 'grid', placeItems: 'center',
                                                                fontSize: 12, fontWeight: 600,
                                                                backgroundColor: index === installStep ? palette.accent : index < installStep ? palette.accentSoft : palette.actionBg,
                                                                color: index === installStep ? '#fff' : index < installStep ? palette.accent : palette.placeholderText,
                                                            }}>
                                                                {index < installStep ? <SvgIcon sx={{ fontSize: 13 }} viewBox="0 0 24 24"><path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z" /></SvgIcon> : index + 1}
                                                            </Box>
                                                            <Typography sx={{ fontSize: 13, color: index === installStep ? palette.text : palette.subtleText }}>{label}</Typography>
                                                        </Box>
                                                    </Box>
                                                ))}
                                            </Box>
                                            <Box sx={{
                                                display: 'grid', gap: 1.75, alignContent: 'start', minWidth: 0,
                                                border: installStep === 1 ? 0 : `1px solid ${palette.border}`, borderRadius: 0, p: 1.5,
                                            }}>
                                                {imageCheckFailed ? <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => setImageCheckRevision(revision => revision + 1)}>{t('appStorePage.installPreparation.retry')}</Button>}>{t('appStorePage.installPreparation.imageCheckFailed')}</Alert> : null}
                                                {installStep === 0 ? (<Box>
                                                    <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{t('appStorePage.install.appIdLabel')}</Typography>
                                                    <TextField
                                                        autoFocus
                                                        error={Boolean(installFieldErrors.appId)}
                                                        fullWidth
                                                        helperText={installFieldErrors.appId
                                                            ?? (installName ? undefined : t('appStorePage.install.appIdRequiredWithRule'))}
                                                        inputRef={appIdInputRef}
                                                        placeholder={t('appStorePage.install.appIdPlaceholder')}
                                                        size="small"
                                                        value={installName}
                                                        onChange={(event) => {
                                                            setInstallFieldErrors((currentValue) => ({ ...currentValue, appId: undefined }))
                                                            setInstallError(null)
                                                            setInstallName(normalizeInstallName(event.target.value))
                                                        }}
                                                        sx={{
                                                            ...installDialogFieldSx,
                                                            '& .MuiOutlinedInput-root': {
                                                                ...installDialogFieldSx['& .MuiOutlinedInput-root'],
                                                                borderRadius: 0,
                                                            },
                                                        }}
                                                    />
                                                </Box>) : null}

                                                {installStep === 1 ? (() => {
                                                    const groups = activeAccess
                                                        ?? [{ id: selectedApp.key ?? 'app', service: selectedApp.key ?? 'app', container_port: 0, protocol: 'tcp' as const, public: true }]
                                                    const sortedGroups = groups.toSorted((left, right) =>
                                                        Number(left.can_bind_domain === false) - Number(right.can_bind_domain === false))
                                                    const publicGroups = sortedGroups.filter((group) => !group.scope || group.scope === 'public')
                                                    const otherGroups = sortedGroups.filter((group) => group.scope && group.scope !== 'public')
                                                    const cardSx = { border: `1px solid ${palette.border}`, borderRadius: 0, overflow: 'hidden' }
                                                    const renderGroup = (group: typeof groups[number]) => (
                                                        <Box
                                                            key={group.id}
                                                            sx={{ display: 'contents' }}
                                                        >
                                                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, minWidth: 0 }}>
                                                                <Typography component="div" sx={{ flex: '0 0 auto', width: 92, textAlign: 'left', fontSize: 13, color: palette.text }}>
                                                                    <span>{group.container_port ? `${group.container_port}/${group.protocol.toUpperCase()}` : '—'}</span>
                                                                    {group.usage?.trim() && <Box component="span" sx={{ display: 'block', color: palette.subtleText, fontSize: 11, overflowWrap: 'anywhere' }}>{group.usage}</Box>}
                                                                </Typography>
                                                                <Typography sx={{ flex: '0 0 auto', fontSize: 13, color: palette.subtleText }}>-</Typography>
                                                                <OutlinedInput
                                                                    size="small"
                                                                    readOnly={!serviceDomains[group.id]?.open}
                                                                    inputRef={(element) => { portInputRefs.current[group.id] = element }}
                                                                    value={serviceDomains[group.id]?.open ? (serviceDomains[group.id]?.port ?? '') : ''}
                                                                    onChange={(event) => {
                                                                        const next = event.target.value.replace(/\D/g, '').slice(0, 5)
                                                                        delete autoSuggestedPortsRef.current[group.id]
                                                                        setPortCheckStates((current) => {
                                                                            const cleared = { ...current }
                                                                            delete cleared[`access-table:${group.id}`]
                                                                            return cleared
                                                                        })
                                                                        setServiceDomains((current) => ({
                                                                            ...current,
                                                                            [group.id]: {
                                                                                ...(current[group.id] ?? { open: true, port: '', platformHost: null, customs: [] }),
                                                                                port: next,
                                                                            },
                                                                        }))
                                                                    }}
                                                                    placeholder={t(serviceDomains[group.id]?.open
                                                                        ? (accessPortPending[group.id] ? 'appStorePage.install.portAllocating' : 'appStorePage.install.portCheck.required')
                                                                        : 'appStorePage.install.accessTable.closedPort')}
                                                                    error={accessPortFieldError(group.id)}




                                                                    sx={{
                                                                        flex: '0 0 auto', width: 140, height: 28, fontSize: 12, borderRadius: 0,
                                                                        backgroundColor: serviceDomains[group.id]?.open ? palette.panelBg : palette.panelSoft,
                                                                        '& .MuiOutlinedInput-input': { py: 0, px: 0.75, height: 28, boxSizing: 'border-box' },
                                                                        '&& .MuiOutlinedInput-notchedOutline': {
                                                                            borderColor: `${accessPortFieldError(group.id) ? palette.danger : palette.border} !important`,
                                                                        },
                                                                        '&&:hover .MuiOutlinedInput-notchedOutline': {
                                                                            borderColor: `${accessPortFieldError(group.id) ? palette.danger : palette.border} !important`,
                                                                        },
                                                                    }}
                                                                    endAdornment={(
                                                                        <InputAdornment position="end" sx={{ mr: -1.5, ml: 0 }}>
                                                                            {serviceDomains[group.id]?.open && (serviceDomains[group.id]?.port ?? '').trim() ? (() => {
                                                                                const portKey = `access-table:${group.id}`
                                                                                const portValue = serviceDomains[group.id]?.port ?? ''
                                                                                const rawPortStatus = portCheckStates[portKey]
                                                                                const duplicatedPort = portValue.trim() !== '' && Object.entries(serviceDomains).some(([gid, entry]) => (
                                                                                    gid !== group.id && entry.open && Number(entry.port) === Number(portValue)
                                                                                    && groups.find((candidate) => candidate.id === gid)?.protocol === group.protocol
                                                                                ))
                                                                                const portStatus: PortCheckStatus | undefined = duplicatedPort ? 'invalid' : rawPortStatus
                                                                                return (
                                                                                    <>
                                                                                        <Tooltip
                                                                                            title={(
                                                                                                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, whiteSpace: 'nowrap' }}>
                                                                                                    <Box component="span">{duplicatedPort ? t('appStorePage.install.portCheck.duplicate') : getPortCheckTooltip(rawPortStatus, portValue)}</Box>
                                                                                                    <Box
                                                                                                        component="button"
                                                                                                        type="button"
                                                                                                        onClick={(event) => {
                                                                                                            event.stopPropagation()
                                                                                                            void handlePortCheck(portKey, portValue, group.protocol === 'udp' ? 'udp' : 'tcp')
                                                                                                        }}
                                                                                                        sx={{
                                                                                                            border: 0, background: 'none', p: 0, cursor: 'pointer',
                                                                                                            fontSize: 12, fontWeight: 500, color: '#93c5fd',
                                                                                                            textDecoration: 'underline', whiteSpace: 'nowrap',
                                                                                                        }}
                                                                                                    >
                                                                                                        {t('appStorePage.install.domainCheck.recheck')}
                                                                                                    </Box>
                                                                                                </Box>
                                                                                            )}
                                                                                            arrow
                                                                                            slotProps={{ tooltip: { sx: { borderRadius: 0, fontSize: 12, px: 1, py: 0.5, whiteSpace: 'nowrap' } } }}
                                                                                        >
                                                                                            <IconButton size="small" disabled={portStatus === 'checking'} onClick={() => void handlePortCheck(portKey, portValue, group.protocol === 'udp' ? 'udp' : 'tcp')} sx={{ p: 0.25 }}>
                                                                                                <PortCheckIcon status={portStatus} size={14} />
                                                                                            </IconButton>
                                                                                        </Tooltip>
                                                                                        <Box sx={{ width: '1px', alignSelf: 'stretch', mx: 0.25, backgroundColor: palette.border }} />
                                                                                    </>
                                                                                )
                                                                            })() : null}
                                                                            <Box sx={{ width: 22, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                                                                                <Tooltip title={t(serviceDomains[group.id]?.open
                                                                                    ? 'appStorePage.install.accessTable.closePort'
                                                                                    : 'appStorePage.install.accessTable.openPort')} arrow>
                                                                                    <IconButton
                                                                                        size="small"
                                                                                        aria-label={t(serviceDomains[group.id]?.open ? 'appStorePage.install.accessTable.closePort' : 'appStorePage.install.accessTable.openPort')}
                                                                                        aria-pressed={Boolean(serviceDomains[group.id]?.open)}
                                                                                        onClick={() => toggleGroupPort(group.id)}
                                                                                        sx={{ p: 0, width: 22, height: 22, color: serviceDomains[group.id]?.open ? palette.accent : palette.placeholderText }}
                                                                                    >
                                                                                        {serviceDomains[group.id]?.open ? <Plug size={13} /> : <Unplug size={13} />}
                                                                                    </IconButton>
                                                                                </Tooltip>
                                                                            </Box>
                                                                        </InputAdornment>
                                                                    )}
                                                                />
                                                                {((serviceDomains[group.id]?.platformHost ?? null) !== null
                                                                    || (serviceDomains[group.id]?.customs ?? []).some((value) => value.trim()))
                                                                    && !serviceDomains[group.id]?.open ? (
                                                                    <>
                                                                        <Tooltip
                                                                            arrow
                                                                            placement="top"
                                                                            slotProps={{
                                                                                popper: { sx: { pointerEvents: 'auto' } },
                                                                                tooltip: {
                                                                                    sx: { borderRadius: 0, whiteSpace: 'nowrap', maxWidth: 'none', fontSize: 12, px: 1, py: 0.5 },
                                                                                },
                                                                            }}
                                                                            title={(
                                                                                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.25 }}>
                                                                                    <Box component="span">{t('appStorePage.install.accessTable.domainOnlyNotice')}</Box>
                                                                                    <Box
                                                                                        component="button"
                                                                                        type="button"
                                                                                        onClick={() => toggleGroupPort(group.id)}
                                                                                        sx={{
                                                                                            border: 0, background: 'none', p: 0, cursor: 'pointer',
                                                                                            fontSize: 12, fontWeight: 500, color: '#93c5fd', whiteSpace: 'nowrap',
                                                                                            '&:hover': { textDecoration: 'underline' },
                                                                                        }}
                                                                                    >
                                                                                        {t('appStorePage.install.accessTable.keepPublic')}
                                                                                    </Box>
                                                                                </Box>
                                                                            )}
                                                                        >
                                                                            <IconButton
                                                                                size="small"
                                                                                sx={{ p: 0.25, flex: '0 0 auto', color: palette.accent }}
                                                                                aria-label={t('appStorePage.install.accessTable.domainOnlyNotice')}
                                                                            >
                                                                                <SvgIcon sx={{ fontSize: 15 }} viewBox="0 0 24 24">
                                                                                    <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z" />
                                                                                </SvgIcon>
                                                                            </IconButton>
                                                                        </Tooltip>
                                                                    </>
                                                                ) : null}
                                                            </Box>
                                                            <Box sx={{ display: 'grid', gap: 0.75, minWidth: 0 }}>
                                                                {(() => {
                                                                    const entry = serviceDomains[group.id] ?? { open: false, port: '', platformHost: null, customs: [] }
                                                                    const rows: Array<{ kind: 'platform' | 'custom'; index: number; value: string }> = []
                                                                    if (entry.platformHost !== null) rows.push({ kind: 'platform', index: -1, value: entry.platformHost })
                                                                    entry.customs.forEach((value, index) => rows.push({ kind: 'custom', index, value }))
                                                                    if (group.can_bind_domain === false) {
                                                                        // Same shape as the "add domain" button, so the column reads evenly.
                                                                        return (
                                                                            <Box sx={{
                                                                                display: 'flex', alignItems: 'center', justifyContent: 'center',
                                                                                height: 32, border: `1px dashed ${palette.borderStrong}`, borderRadius: 0,
                                                                                color: palette.placeholderText, fontSize: 12.5,
                                                                            }}>
                                                                                {t('appStorePage.install.accessTable.noDomain')}
                                                                            </Box>
                                                                        )
                                                                    }
                                                                    if (rows.length === 0) {
                                                                        return (
                                                                            <Box
                                                                                component="button"
                                                                                type="button"
                                                                                onClick={() => addServiceDomain(group.id)}
                                                                                sx={{
                                                                                    display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 0.5,
                                                                                    height: 32, border: `1px dashed ${palette.borderStrong}`, borderRadius: 0,
                                                                                    background: 'none', color: palette.subtleText, fontSize: 12.5, cursor: 'pointer',
                                                                                    '&:hover': { color: palette.accent, borderColor: palette.accent },
                                                                                }}
                                                                            >
                                                                                <SvgIcon sx={{ fontSize: 15, fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round' }} viewBox="0 0 24 24"><path d="M5 12h14" /><path d="M12 5v14" /></SvgIcon>
                                                                                {t('appStorePage.install.addCustomDomain')}
                                                                            </Box>
                                                                        )
                                                                    }
                                                                    return rows.map((row, rowIndex) => (
                                                                        <Box key={`${row.kind}-${row.index}`} sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                                                            {row.kind === 'platform' ? (
                                                                                <Box sx={{
                                                                                    position: 'relative', flex: 1, minWidth: 0, height: 32,
                                                                                    border: '1px solid', borderColor: ['invalid', 'duplicate', 'conflict'].includes(domainStatusOf(row.value)) ? palette.danger : palette.border, borderRadius: 0,
                                                                                    '&:focus-within': { borderColor: palette.accent },
                                                                                }}>
                                                                                    <Box sx={{
                                                                                        position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', px: 1,
                                                                                        pointerEvents: 'none', fontSize: 13, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', right: 'auto', width: 'calc(100% - 30px)',
                                                                                        color: row.value ? palette.text : palette.placeholderText,
                                                                                    }}>
                                                                                        {row.value ? (
                                                                                            <>
                                                                                                {(() => {
                                                                                                    const suffix = domainSuffix
                                                                                                    const hasSuffix = Boolean(suffix) && row.value.toLowerCase().endsWith(suffix.toLowerCase())
                                                                                                    return (
                                                                                                        <>
                                                                                                            {hasSuffix ? row.value.slice(0, row.value.length - suffix.length) : row.value}
                                                                                                            {hasSuffix ? (
                                                                                                                <Box component="span" sx={{ color: palette.accent, borderBottom: `1px dashed ${palette.accent}` }}>
                                                                                                                    {suffix}
                                                                                                                </Box>
                                                                                                            ) : null}
                                                                                                        </>
                                                                                                    )
                                                                                                })()}
                                                                                            </>
                                                                                        ) : t('appStorePage.install.customDomainPlaceholder')}
                                                                                    </Box>
                                                                                    <Box
                                                                                        component="input"
                                                                                        value={row.value}
                                                                                        onChange={(event) => updateServiceDomain(group.id, -1, event.target.value)}
                                                                                        sx={{
                                                                                            position: 'absolute', inset: 0, width: '100%', height: '100%', px: 1,
                                                                                            border: 0, outline: 0, background: 'transparent', caretColor: palette.text,
                                                                                            fontSize: 13, color: 'transparent',
                                                                                        }}
                                                                                    />
                                                                                    {renderDomainStatus(row.value)}
                                                                                </Box>
                                                                            ) : (
                                                                                <Box sx={{
                                                                                    position: 'relative', flex: 1, minWidth: 0, height: 32,
                                                                                    border: '1px solid', borderColor: ['invalid', 'duplicate', 'conflict'].includes(domainStatusOf(row.value)) ? palette.danger : palette.border, borderRadius: 0,
                                                                                    '&:focus-within': { borderColor: palette.accent },
                                                                                }}>
                                                                                    <Box sx={{
                                                                                        position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', px: 1,
                                                                                        pointerEvents: 'none', fontSize: 13, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', right: 'auto', width: 'calc(100% - 30px)',
                                                                                        color: row.value ? palette.text : palette.placeholderText,
                                                                                    }}>
                                                                                        {row.value ? (
                                                                                            <>
                                                                                                {(() => {
                                                                                                    const suffix = domainSuffix
                                                                                                    const hasSuffix = Boolean(suffix) && row.value.toLowerCase().endsWith(suffix.toLowerCase())
                                                                                                    return (
                                                                                                        <>
                                                                                                            {hasSuffix ? row.value.slice(0, row.value.length - suffix.length) : row.value}
                                                                                                            {hasSuffix ? (
                                                                                                                <Box component="span" sx={{ color: palette.accent, borderBottom: `1px dashed ${palette.accent}` }}>
                                                                                                                    {suffix}
                                                                                                                </Box>
                                                                                                            ) : null}
                                                                                                        </>
                                                                                                    )
                                                                                                })()}
                                                                                            </>
                                                                                        ) : t('appStorePage.install.customDomainPlaceholder')}
                                                                                    </Box>
                                                                                    <Box
                                                                                        component="input"
                                                                                        value={row.value}
                                                                                        onChange={(event) => updateServiceDomain(group.id, row.index, event.target.value)}
                                                                                        sx={{
                                                                                            position: 'absolute', inset: 0, width: '100%', height: '100%', px: 1,
                                                                                            border: 0, outline: 0, background: 'transparent', caretColor: palette.text,
                                                                                            fontSize: 13, color: 'transparent',
                                                                                        }}
                                                                                    />
                                                                                    {renderDomainStatus(row.value)}
                                                                                </Box>
                                                                            )}
                                                                            <IconButton
                                                                                size="small"
                                                                                onClick={() => removeServiceDomain(group.id, row.kind, row.index)}
                                                                                sx={{ width: 26, height: 26, color: palette.subtleText, '&:hover': { color: palette.danger, backgroundColor: 'transparent' } }}
                                                                                aria-label={t('appStorePage.install.removeCustomDomain')}
                                                                            >
                                                                                <SvgIcon sx={{ fontSize: 16, fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round' }} viewBox="0 0 24 24"><path d="M5 12h14" /></SvgIcon>
                                                                            </IconButton>
                                                                            {rowIndex === rows.length - 1 ? (
                                                                                <IconButton
                                                                                    size="small"
                                                                                    onClick={() => addServiceDomain(group.id)}
                                                                                    sx={{ width: 26, height: 26, color: palette.subtleText, '&:hover': { color: palette.accent, backgroundColor: 'transparent' } }}
                                                                                    aria-label={t('appStorePage.install.addCustomDomain')}
                                                                                >
                                                                                    <SvgIcon sx={{ fontSize: 15, fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round' }} viewBox="0 0 24 24"><path d="M5 12h14" /><path d="M12 5v14" /></SvgIcon>
                                                                                </IconButton>
                                                                            ) : (
                                                                                <Box sx={{ width: 26, flex: '0 0 auto' }} />
                                                                            )}
                                                                        </Box>
                                                                    ))
                                                                })()}
                                                            </Box>
                                                        </Box>
                                                    )
                                                    const renderRows = (editable: typeof groups) => {
                                                        const byService = new Map<string, typeof groups>()
                                                        for (const row of editable) {
                                                            const rows = byService.get(row.service) ?? []
                                                            rows.push(row)
                                                            byService.set(row.service, rows)
                                                        }
                                                        let offset = 0
                                                        return [...byService].flatMap(([name, rows]) => {
                                                            const start = offset + 1
                                                            offset += rows.length
                                                            const purpose = rows.find(row => row.purpose?.trim())?.purpose
                                                            const roles = [...new Set(rows.flatMap(row => row.endpoints?.flatMap(endpoint => endpoint.roles ?? []) ?? []))]
                                                            return [
                                                                <Box key={name} sx={{ gridColumn: 1, gridRow: `${start} / span ${rows.length}`, alignSelf: 'stretch', display: 'grid', alignContent: 'center', px: 1.5, py: 1, overflowWrap: 'anywhere', borderTop: start > 1 ? `1px solid ${palette.border}` : 0 }}>
                                                                    <Typography sx={{ fontSize: 13, color: palette.text }}>{name}</Typography>
                                                                    {purpose || roles.length ? <Typography sx={{ fontSize: 12, color: palette.subtleText }}>{purpose || roles.join(' · ')}</Typography> : null}
                                                                </Box>,
                                                                ...rows.map((row, index) => {
                                                                    const gridRow = start + index
                                                                    const borderTop = gridRow > 1 ? `1px solid ${palette.border}` : 0
                                                                    return <Box key={`${name}:${row.container_port}/${row.protocol}`} sx={{
                                                                        display: 'contents',
                                                                        '& > div > :nth-child(1)': { gridColumn: 2, gridRow, borderTop, alignSelf: 'stretch', alignItems: 'center', py: 1.25 },
                                                                        '& > div > :nth-child(2)': { gridColumn: 3, gridRow, borderTop, alignSelf: 'stretch', alignContent: 'center', pr: 1.5, py: 1.25 },
                                                                    }}>
                                                                        {renderGroup(row)}
                                                                    </Box>
                                                                }),
                                                            ]
                                                        })
                                                    }
                                                    const installRowsSx = { display: 'grid', gridTemplateColumns: installAccessGrid, columnGap: 1 }
                                                    return (
                                                        <Box sx={{ display: 'grid', gap: 1, minWidth: 0 }}>
                                                            {(publicGroups.length > 0 || otherGroups.length > 0) ? (
                                                                <Box role="group" aria-label={t('appStorePage.install.accessTable.service')} sx={{ ...cardSx, overflowX: 'auto' }}>
                                                                    <Box sx={{ minWidth: 600 }}>
                                                                        <Box sx={{ ...installRowsSx, py: 0.875, backgroundColor: palette.panelSoft, borderBottom: `1px solid ${palette.border}` }}>
                                                                            <Typography sx={{ pl: 1.5, fontSize: 12, color: palette.subtleText }}>{t('appStorePage.install.accessTable.service')}</Typography>
                                                                            <Typography sx={{ fontSize: 12, color: palette.subtleText }}>{t('appStorePage.install.accessTable.port')}</Typography>
                                                                            <Typography sx={{ fontSize: 12, color: palette.subtleText }}>{t('appStorePage.install.accessTable.domain')}</Typography>
                                                                        </Box>
                                                                        {publicGroups.length > 0 ? (
                                                                            <Box sx={{ ...installRowsSx }}>{renderRows(publicGroups)}</Box>
                                                                        ) : null}
                                                                        {showOtherServices && otherGroups.length > 0 ? (
                                                                            <Box sx={{ ...installRowsSx, borderTop: publicGroups.length > 0 ? `1px solid ${palette.border}` : 0 }}>{renderRows(otherGroups)}</Box>
                                                                        ) : null}
                                                                        {otherGroups.length > 0 ? (
                                                                            <Box sx={{ display: 'flex', justifyContent: 'flex-end', px: 1.5, pt: 0.125, pb: 0.5 }}>
                                                                                <Button
                                                                                    aria-expanded={showOtherServices}
                                                                                    aria-label={t(showOtherServices ? 'appStorePage.install.hideOtherServices' : 'appStorePage.install.showOtherServices')}
                                                                                    onClick={() => setShowOtherServices((shown) => !shown)}
                                                                                    sx={{ minWidth: 0, minHeight: 26, px: 0, py: 0, gap: 0.5, borderRadius: 0, color: palette.subtleText, fontSize: 12, fontWeight: 400, textTransform: 'none', '&:hover': { color: palette.accent, backgroundColor: 'transparent' } }}
                                                                                >
                                                                                    {t(showOtherServices ? 'appStorePage.install.hideOtherServices' : 'appStorePage.install.showOtherServices')}
                                                                                    <ChevronDown aria-hidden="true" size={14} style={{ transform: showOtherServices ? 'rotate(180deg)' : undefined }} />
                                                                                </Button>
                                                                            </Box>
                                                                        ) : null}
                                                                    </Box>
                                                                </Box>
                                                            ) : null}
                                                        </Box>
                                                    )
                                                })() : null}

                                                {installStep === 0 ? (<Box>
                                                    {installDistributions.length > 1 && <Box sx={{ mb: 2 }}>
                                                        <Typography id="app-store-install-edition-label" sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{t('appStorePage.install.distributionLabel')}</Typography>
                                                        <TextField
                                                            select fullWidth size="small" sx={versionFieldSx}
                                                            value={selectedDist}
                                                            slotProps={{ select: { MenuProps: installDialogSelectMenuProps, labelId: 'app-store-install-edition-label' } }}
                                                            onChange={(event) => {
                                                                const dist = event.target.value
                                                                const versions = installDistributions.find((item) => item.dist === dist)?.versions ?? []
                                                                setSelectedDist(dist)
                                                                setSelectedVersion(getDefaultAppStoreInstallVersion(versions))
                                                                setRegistryUsername('')
                                                                setRegistryPassword('')
                                                                setInstallError(null)
                                                                setSelectedInstallProfile(null)
                                                                setInstallSettings(selectedApp.settings ?? {})
                                                            }}
                                                        >
                                                            {installDistributions.map(({ dist }) => (
                                                                <MenuItem key={dist} value={dist}>{t(`appStorePage.install.editionNames.${dist}`, { defaultValue: dist })}</MenuItem>
                                                            ))}
                                                        </TextField>
                                                    </Box>}
                                                    <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{t('appStorePage.install.versionLabel')}</Typography>
                                                    {availableVersions.length > 1 ? (
                                                        <TextField
                                                            select
                                                            fullWidth
                                                            size="small"
                                                            value={selectedVersion}
                                                            onChange={(event) => {
                                                                setInstallError(null)
                                                                setSelectedVersion(event.target.value)
                                                                setRegistryUsername('')
                                                                setRegistryPassword('')
                                                            }}
                                                            sx={versionFieldSx}
                                                            slotProps={{
                                                                select: {
                                                                    MenuProps: installDialogSelectMenuProps,
                                                                    renderValue: (value) => (
                                                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
                                                                            <span>{String(value)}</span>
                                                                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, ml: 'auto' }}>
                                                                                {prewarmStatusNode}
                                                                            </Box>
                                                                        </Box>
                                                                    ),
                                                                },
                                                            }}
                                                        >
                                                            {availableVersions.map((version) => (
                                                                <MenuItem key={version} value={version}>
                                                                    {version}
                                                                </MenuItem>
                                                            ))}
                                                        </TextField>
                                                    ) : (
                                                        <TextField
                                                            fullWidth
                                                            size="small"
                                                            value={effectiveVersionLabel}
                                                            slotProps={{
                                                                input: {
                                                                    readOnly: true,
                                                                    endAdornment: prewarmStatusNode ? (
                                                                        <InputAdornment position="end" sx={{ gap: 1 }}>
                                                                            {prewarmStatusNode}
                                                                        </InputAdornment>
                                                                    ) : undefined,
                                                                },
                                                            }}
                                                            sx={{
                                                                ...versionFieldSx,
                                                                '& .MuiOutlinedInput-root': {
                                                                    ...installDialogFieldSx['& .MuiOutlinedInput-root'],
                                                                    backgroundColor: palette.panelSoft,
                                                                },
                                                                '& .MuiInputBase-input': {
                                                                    ...appStoreControlTextSx,
                                                                    color: palette.text,
                                                                    WebkitTextFillColor: palette.text,
                                                                },
                                                            }}
                                                        />
                                                    )}
                                                    {showLatestVersionWarning ? (
                                                        <Box component="span" sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mt: 0.75, fontSize: 12, color: palette.warning }}>
                                                            <SvgIcon viewBox="0 0 24 24" sx={{ fontSize: 15, color: palette.warning }}>
                                                                <path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z" />
                                                            </SvgIcon>
                                                            {t('appStorePage.install.latestVersionWarning')}
                                                        </Box>
                                                    ) : null}
                                                    {serviceInstallErrorMessage ? (
                                                        <Alert severity="warning" sx={{ mt: 1.25, borderRadius: 0 }}>
                                                            {serviceInstallErrorMessage}
                                                        </Alert>
                                                    ) : null}
                                                    {requiresImageAuth ? (
                                                        <Box
                                                            component="fieldset"
                                                            sx={{
                                                                mt: 1.5,
                                                                p: { xs: 1.25, md: 1.5 },
                                                                border: `1px solid ${palette.border}`,
                                                                borderRadius: '4px',
                                                                backgroundColor: palette.panelSoft,
                                                                minWidth: 0,
                                                            }}
                                                        >
                                                            <Typography component="legend" sx={{ px: 0.75, fontSize: 14, fontWeight: 500, color: palette.text, backgroundColor: palette.panelSoft }}>
                                                                {t('appStorePage.install.registryAuth.title')}
                                                            </Typography>
                                                            <Typography sx={{ mb: 1.25, fontSize: 12.5, lineHeight: 1.55, color: palette.subtleText }}>
                                                                {t('appStorePage.install.registryAuth.description', { registry: imageAuthRegistry || 'registry' })}
                                                            </Typography>
                                                            <Box sx={{
                                                                display: 'grid',
                                                                gap: 1.25,
                                                                gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))' },
                                                            }}>
                                                                <Box sx={{ minWidth: 0 }}>
                                                                    <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                                                        {t('appStorePage.install.registryAuth.username')}
                                                                    </Typography>
                                                                    <TextField
                                                                        fullWidth
                                                                        autoComplete="off"
                                                                        size="small"
                                                                        placeholder={t('appStorePage.install.registryAuth.usernamePlaceholder')}
                                                                        value={registryUsername}
                                                                        error={Boolean(installFieldErrors.registryAuth)}
                                                                        onChange={(event) => {
                                                                            setRegistryUsername(event.target.value)
                                                                            if (installFieldErrors.registryAuth) {
                                                                                setInstallFieldErrors((currentValue) => ({ ...currentValue, registryAuth: undefined }))
                                                                            }
                                                                        }}
                                                                        sx={externalDatabaseFieldSx}
                                                                    />
                                                                </Box>
                                                                <Box sx={{ minWidth: 0 }}>
                                                                    <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                                                        {t('appStorePage.install.registryAuth.password')}
                                                                    </Typography>
                                                                    <TextField
                                                                        fullWidth
                                                                        autoComplete="new-password"
                                                                        size="small"
                                                                        type={isRegistryPasswordVisible ? 'text' : 'password'}
                                                                        placeholder={t('appStorePage.install.registryAuth.passwordPlaceholder')}
                                                                        value={registryPassword}
                                                                        error={Boolean(installFieldErrors.registryAuth)}
                                                                        onChange={(event) => {
                                                                            setRegistryPassword(event.target.value)
                                                                            if (installFieldErrors.registryAuth) {
                                                                                setInstallFieldErrors((currentValue) => ({ ...currentValue, registryAuth: undefined }))
                                                                            }
                                                                        }}
                                                                        slotProps={{
                                                                            input: {
                                                                                endAdornment: (
                                                                                    <InputAdornment position="end">
                                                                                        <IconButton
                                                                                            aria-label={isRegistryPasswordVisible ? t('appStorePage.install.databaseProfile.hidePassword') : t('appStorePage.install.databaseProfile.showPassword')}
                                                                                            edge="end"
                                                                                            onClick={() => setIsRegistryPasswordVisible((currentValue) => !currentValue)}
                                                                                        >
                                                                                            <DatabasePasswordVisibilityIcon visible={isRegistryPasswordVisible} />
                                                                                        </IconButton>
                                                                                    </InputAdornment>
                                                                                ),
                                                                            },
                                                                        }}
                                                                        sx={externalDatabaseFieldSx}
                                                                    />
                                                                </Box>
                                                            </Box>
                                                            {installFieldErrors.registryAuth ? (
                                                                <Typography role="alert" sx={{ mt: 1, fontSize: 12.5, lineHeight: 1.5, color: palette.danger }}>
                                                                    {installFieldErrors.registryAuth}
                                                                </Typography>
                                                            ) : null}
                                                        </Box>
                                                    ) : null}
                                                </Box>) : null}

                                                {installStep === 0 ? (<>
                                                    {Object.keys(selectedAppProfiles).length > 0 && databaseOptions.length === 0 ? (
                                                        <Box sx={{ pt: 0.5 }}>
                                                            <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                                                {t('appStorePage.install.databaseProfile.label')}
                                                            </Typography>
                                                            <TextField
                                                                select
                                                                fullWidth
                                                                size="small"
                                                                value={selectedInstallProfile ?? ''}
                                                                helperText={isExternalDatabaseProfile && externalDatabaseHelp ? (
                                                                    <Box component="span" sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5 }}>
                                                                        <SvgIcon viewBox="0 0 24 24" sx={{ mt: '1px', flexShrink: 0, fontSize: 15, color: palette.warning }}>
                                                                            <path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z" />
                                                                        </SvgIcon>
                                                                        <Box component="span">{externalDatabaseHelp}</Box>
                                                                    </Box>
                                                                ) : undefined}
                                                                onChange={(event) => {
                                                                    const profile = event.target.value || null
                                                                    setInstallError(null)
                                                                    setInstallFieldErrors({})
                                                                    setPortCheckStates({})
                                                                    setTestedDatabaseConnectionSignature(null)
                                                                    if (profile) {
                                                                        setProfileInstallSettings((currentValue) => {
                                                                            const userModifiedSharedSettings = Object.fromEntries(
                                                                                Object.entries(installSettings).filter(([key, value]) => (
                                                                                    !externalDatabaseSettingKeys.includes(key)
                                                                                    && value !== selectedAppSettings[key]
                                                                                )),
                                                                            )
                                                                            return {
                                                                                ...currentValue,
                                                                                [profile]: {
                                                                                    ...(currentValue[profile] ?? selectedAppProfiles[profile]?.settings ?? {}),
                                                                                    ...userModifiedSharedSettings,
                                                                                },
                                                                            }
                                                                        })
                                                                    }
                                                                    setSelectedInstallProfile(profile)
                                                                }}
                                                                sx={{
                                                                    ...installDialogFieldSx,
                                                                    '& .MuiSelect-select': { ...appStoreControlTextSx, color: palette.text },
                                                                    '& .MuiFormHelperText-root': {
                                                                        color: palette.warning,
                                                                        whiteSpace: 'normal',
                                                                        overflowWrap: 'anywhere',
                                                                        lineHeight: 1.5,
                                                                    },
                                                                }}
                                                                slotProps={{ select: { MenuProps: installDialogSelectMenuProps, displayEmpty: true } }}
                                                            >
                                                                <MenuItem value="">{t('appStorePage.install.databaseProfile.builtIn')}</MenuItem>
                                                                {Object.entries(selectedAppProfiles)
                                                                    .map(([profile, metadata]) => (
                                                                        <MenuItem key={profile} value={profile}>
                                                                            {metadata.is_external_database
                                                                                ? t('appStorePage.install.databaseProfile.custom')
                                                                                : profile.replace(/-/g, ' ')}
                                                                        </MenuItem>
                                                                    ))}
                                                            </TextField>

                                                            {isExternalDatabaseProfile ? (
                                                                <Box
                                                                    component="fieldset"
                                                                    sx={{
                                                                        mt: 1.5,
                                                                        p: { xs: 1.25, md: 1.5 },
                                                                        border: `1px solid ${palette.border}`,
                                                                        borderRadius: '4px',
                                                                        backgroundColor: palette.panelSoft,
                                                                        minWidth: 0,
                                                                    }}
                                                                >
                                                                    <Typography component="legend" sx={{ px: 0.75, fontSize: 14, fontWeight: 500, color: palette.text, backgroundColor: palette.panelSoft }}>
                                                                        {t('appStorePage.install.databaseProfile.connection')}
                                                                    </Typography>
                                                                    <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'repeat(6, minmax(0, 1fr))' }, gap: 1.25 }}>
                                                                        {displayedProfileInstallSettings.map(([key, value]) => (
                                                                            <Box
                                                                                key={key}
                                                                                sx={{
                                                                                    gridColumn: {
                                                                                        xs: 'span 1',
                                                                                        md: key === 'W9_DB_HOST_SET' ? 'span 3' : key === 'W9_DB_PORT_SET' ? 'span 1' : key === 'W9_DB_NAME_SET' ? 'span 2' : 'span 3',
                                                                                    },
                                                                                }}
                                                                            >
                                                                                <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{getDatabaseSettingLabel(key)}</Typography>
                                                                                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
                                                                                    <TextField
                                                                                        error={Boolean(installFieldErrors.settings?.[key])}
                                                                                        fullWidth
                                                                                        inputRef={(element) => {
                                                                                            installSettingInputRefs.current[key] = element
                                                                                        }}
                                                                                        size="small"
                                                                                        type={key === 'W9_DB_PASSWORD_SET' && !isDatabasePasswordVisible ? 'password' : 'text'}
                                                                                        value={value}
                                                                                        onChange={(event) => {
                                                                                            const profile = selectedInstallProfile
                                                                                            if (!profile) {
                                                                                                return
                                                                                            }
                                                                                            setInstallFieldErrors((currentValue) => ({
                                                                                                ...currentValue,
                                                                                                settings: currentValue.settings ? { ...currentValue.settings, [key]: undefined } : currentValue.settings,
                                                                                            }))
                                                                                            setInstallError(null)
                                                                                            setTestedDatabaseConnectionSignature(null)
                                                                                            setProfileInstallSettings((currentValue) => ({
                                                                                                ...currentValue,
                                                                                                [profile]: {
                                                                                                    ...(currentValue[profile] ?? selectedProfileTemplateSettings),
                                                                                                    [key]: event.target.value,
                                                                                                },
                                                                                            }))
                                                                                        }}
                                                                                        slotProps={{
                                                                                            input: key === 'W9_DB_PASSWORD_SET' ? {
                                                                                                endAdornment: (
                                                                                                    <InputAdornment position="end">
                                                                                                        <IconButton
                                                                                                            aria-label={isDatabasePasswordVisible ? t('appStorePage.install.databaseProfile.hidePassword') : t('appStorePage.install.databaseProfile.showPassword')}
                                                                                                            edge="end"
                                                                                                            onClick={() => setIsDatabasePasswordVisible((currentValue) => !currentValue)}
                                                                                                        >
                                                                                                            <DatabasePasswordVisibilityIcon visible={isDatabasePasswordVisible} />
                                                                                                        </IconButton>
                                                                                                    </InputAdornment>
                                                                                                ),
                                                                                            } : undefined,
                                                                                            htmlInput: key.toLowerCase().includes('port')
                                                                                                ? { inputMode: 'numeric', pattern: '[0-9]*' }
                                                                                                : undefined,
                                                                                        }}
                                                                                        sx={{
                                                                                            ...installDialogFieldSx,
                                                                                            '& .MuiInputBase-input': {
                                                                                                ...appStoreControlTextSx,
                                                                                                color: palette.text,
                                                                                                WebkitTextFillColor: palette.text,
                                                                                            },
                                                                                        }}
                                                                                    />
                                                                                    {key === 'W9_DB_PASSWORD_SET' ? (
                                                                                        <Button
                                                                                            disabled={isTestingDatabase}
                                                                                            onClick={async () => {
                                                                                                const databaseErrors = getExternalDatabaseValidationErrors(effectiveInstallSettings, displayedProfileInstallSettings.map(([key]) => key))
                                                                                                if (Object.keys(databaseErrors).length > 0) {
                                                                                                    setInstallFieldErrors({ settings: databaseErrors })
                                                                                                    setInstallError(Object.values(databaseErrors)[0] ?? null)
                                                                                                    installSettingInputRefs.current[Object.keys(databaseErrors)[0]]?.focus()
                                                                                                    return
                                                                                                }
                                                                                                setIsTestingDatabase(true)
                                                                                                setInstallError(null)
                                                                                                setInstallFeedback(null)
                                                                                                try {
                                                                                                    if (!selectedInstallProfile) {
                                                                                                        return
                                                                                                    }
                                                                                                    await testExternalDatabaseConnection(selectedApp, selectedVersion, selectedInstallProfile, effectiveInstallSettings)
                                                                                                    setTestedDatabaseConnectionSignature(getDatabaseConnectionSignature(selectedInstallProfile, effectiveInstallSettings, displayedProfileInstallSettings.map(([key]) => key)))
                                                                                                    setInstallFeedback({ severity: 'success', message: t('appStorePage.install.databaseConnection.success') })
                                                                                                } catch (error) {
                                                                                                    const message = error instanceof Error ? error.message : t('appStorePage.install.databaseConnection.failed')
                                                                                                    setInstallToastRevision((currentValue) => currentValue + 1)
                                                                                                    setInstallError(
                                                                                                        /Unable to connect to the specified database\.?/i.test(message)
                                                                                                            ? t('appStorePage.install.databaseConnection.failed')
                                                                                                            : message,
                                                                                                    )
                                                                                                } finally {
                                                                                                    setIsTestingDatabase(false)
                                                                                                }
                                                                                            }}
                                                                                            variant="outlined"
                                                                                            size="small"
                                                                                            sx={{ flexShrink: 0, minWidth: 96, height: 40, borderRadius: '4px', textTransform: 'none' }}
                                                                                        >
                                                                                            {isTestingDatabase ? t('appStorePage.install.databaseConnection.testing') : t('appStorePage.install.databaseConnection.test')}
                                                                                        </Button>
                                                                                    ) : null}
                                                                                </Box>
                                                                            </Box>
                                                                        ))}
                                                                    </Box>
                                                                </Box>
                                                            ) : null}
                                                        </Box>
                                                    ) : null}
                                                    {databaseOptions.length > 0 ? (
                                                        <Box sx={{ pt: 0.5, display: 'grid', gap: 1.5 }}>
                                                            {databaseOptions.map((option) => {
                                                                const mode = externalDatabaseModeOf(option)
                                                                const form = externalDatabaseFormOf(option)
                                                                const isExternal = mode === 'external'
                                                                const fieldError = (field: keyof ExternalDatabaseFormValue) => (
                                                                    installFieldErrors.externalDatabases?.[`${option.service}.${field}`]
                                                                )
                                                                const updateField = (field: keyof ExternalDatabaseFormValue, value: string) => (
                                                                    updateExternalDatabaseForm(option.service, { [field]: value })
                                                                )
                                                                const isTesting = externalDatabaseTestingService === option.service
                                                                const isTested = testedExternalDatabaseSignatures[option.service] === externalDatabaseFormSignature(option.service, form)
                                                                return (
                                                                    <Box key={option.service}>
                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>
                                                                            {t('appStorePage.install.databaseProfile.label')}
                                                                        </Typography>
                                                                        <TextField
                                                                            select
                                                                            fullWidth
                                                                            size="small"
                                                                            value={mode}
                                                                            onChange={(event) => updateExternalDatabaseMode(option.service, event.target.value as 'internal' | 'external')}
                                                                            sx={{
                                                                                ...externalDatabaseFieldSx,
                                                                                '& .MuiSelect-select': { ...appStoreControlTextSx, color: palette.text },
                                                                            }}
                                                                            slotProps={{ select: { MenuProps: installDialogSelectMenuProps } }}
                                                                        >
                                                                            {!option.external_only ? (
                                                                                <MenuItem value="internal">{t('appStorePage.install.databaseProfile.builtIn')}</MenuItem>
                                                                            ) : null}
                                                                            <MenuItem value="external">{t('appStorePage.install.databaseProfile.custom')}</MenuItem>
                                                                        </TextField>

                                                                        {isExternal && option.note ? (
                                                                            <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5, mt: 0.75, color: palette.warning, fontSize: 12, lineHeight: 1.5 }}>
                                                                                <SvgIcon viewBox="0 0 24 24" sx={{ mt: '1px', flexShrink: 0, fontSize: 15, color: palette.warning }}>
                                                                                    <path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z" />
                                                                                </SvgIcon>
                                                                                <Box component="span" sx={{ overflowWrap: 'anywhere' }}>{option.note}</Box>
                                                                            </Box>
                                                                        ) : null}

                                                                        {isExternal ? (
                                                                            <Box
                                                                                component="fieldset"
                                                                                sx={{
                                                                                    mt: 1.5,
                                                                                    p: { xs: 1.25, md: 1.5 },
                                                                                    border: `1px solid ${palette.border}`,
                                                                                    borderRadius: '4px',
                                                                                    backgroundColor: palette.panelSoft,
                                                                                    minWidth: 0,
                                                                                }}
                                                                            >
                                                                                <Typography component="legend" sx={{ px: 0.75, fontSize: 14, fontWeight: 500, color: palette.text, backgroundColor: palette.panelSoft }}>
                                                                                    {t('appStorePage.install.databaseProfile.connection')}
                                                                                </Typography>
                                                                                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'repeat(6, minmax(0, 1fr))' }, gap: 1.25 }}>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 3' }, minWidth: 0 }}>
                                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{externalDatabaseFieldLabel(option, 'host')}</Typography>
                                                                                        <TextField
                                                                                            fullWidth
                                                                                            size="small"
                                                                                            value={form.host}
                                                                                            error={Boolean(fieldError('host'))}
                                                                                            helperText={fieldError('host')}
                                                                                            onChange={(event) => updateField('host', event.target.value)}
                                                                                            sx={externalDatabaseFieldSx}
                                                                                        />
                                                                                    </Box>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 1' }, minWidth: 0 }}>
                                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{externalDatabaseFieldLabel(option, 'port')}</Typography>
                                                                                        <TextField
                                                                                            fullWidth
                                                                                            size="small"
                                                                                            value={form.port}
                                                                                            error={Boolean(fieldError('port'))}
                                                                                            helperText={fieldError('port')}
                                                                                            onChange={(event) => updateField('port', event.target.value.replace(/\D/g, '').slice(0, 5))}
                                                                                            slotProps={{ htmlInput: { inputMode: 'numeric', pattern: '[0-9]*' } }}
                                                                                            sx={externalDatabaseFieldSx}
                                                                                        />
                                                                                    </Box>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 2' }, minWidth: 0 }}>
                                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{externalDatabaseFieldLabel(option, 'database')}</Typography>
                                                                                        <TextField
                                                                                            fullWidth
                                                                                            size="small"
                                                                                            value={form.database}
                                                                                            error={Boolean(fieldError('database'))}
                                                                                            helperText={fieldError('database')}
                                                                                            onChange={(event) => updateField('database', event.target.value)}
                                                                                            sx={externalDatabaseFieldSx}
                                                                                        />
                                                                                    </Box>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 3' }, minWidth: 0 }}>
                                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{externalDatabaseFieldLabel(option, 'user')}</Typography>
                                                                                        <TextField
                                                                                            fullWidth
                                                                                            size="small"
                                                                                            value={form.user}
                                                                                            error={Boolean(fieldError('user'))}
                                                                                            helperText={fieldError('user')}
                                                                                            onChange={(event) => updateField('user', event.target.value)}
                                                                                            sx={externalDatabaseFieldSx}
                                                                                        />
                                                                                    </Box>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 2' }, minWidth: 0 }}>
                                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{externalDatabaseFieldLabel(option, 'password')}</Typography>
                                                                                        <TextField
                                                                                            fullWidth
                                                                                            size="small"
                                                                                            type={isDatabasePasswordVisible ? 'text' : 'password'}
                                                                                            value={form.password}
                                                                                            error={Boolean(fieldError('password'))}
                                                                                            helperText={fieldError('password')}
                                                                                            onChange={(event) => updateField('password', event.target.value)}
                                                                                            slotProps={{
                                                                                                input: {
                                                                                                    endAdornment: (
                                                                                                        <InputAdornment position="end">
                                                                                                            <IconButton
                                                                                                                aria-label={isDatabasePasswordVisible ? t('appStorePage.install.databaseProfile.hidePassword') : t('appStorePage.install.databaseProfile.showPassword')}
                                                                                                                edge="end"
                                                                                                                onClick={() => setIsDatabasePasswordVisible((currentValue) => !currentValue)}
                                                                                                            >
                                                                                                                <DatabasePasswordVisibilityIcon visible={isDatabasePasswordVisible} />
                                                                                                            </IconButton>
                                                                                                        </InputAdornment>
                                                                                                    ),
                                                                                                },
                                                                                            }}
                                                                                            sx={externalDatabaseFieldSx}
                                                                                        />
                                                                                    </Box>
                                                                                    <Box sx={{ gridColumn: { xs: 'span 1', md: 'span 1' }, display: 'flex', alignItems: 'flex-start', justifyContent: 'flex-end', pt: { xs: 0, md: '25px' } }}>
                                                                                        <Button
                                                                                            variant="outlined"
                                                                                            size="small"
                                                                                            color={isTested ? 'success' : 'primary'}
                                                                                            disabled={isTesting}
                                                                                            onClick={() => void handleTestExternalDatabase(option)}
                                                                                            sx={{ width: { xs: '100%', md: 96 }, minWidth: 96, height: 40, borderRadius: '4px', textTransform: 'none' }}
                                                                                        >
                                                                                            {isTesting
                                                                                                ? t('appStorePage.install.databaseConnection.testing')
                                                                                                : isTested
                                                                                                    ? t('appStorePage.install.databaseConnection.tested')
                                                                                                    : t('appStorePage.install.databaseConnection.test')}
                                                                                        </Button>
                                                                                    </Box>
                                                                                </Box>
                                                                            </Box>
                                                                        ) : null}
                                                                    </Box>
                                                                )
                                                            })}
                                                        </Box>
                                                    ) : null}
                                                    {portRangeExhausted ? (
                                                        <Alert severity="warning" sx={{ fontSize: 13, gridColumn: '1 / -1' }}>
                                                            {t('appStorePage.install.portRange.exhaustedPrefix')}
                                                            <Link
                                                                component={RouterLink}
                                                                to="/settings#application-ports"
                                                                sx={{ color: 'inherit', textDecoration: 'underline', textUnderlineOffset: '2px' }}
                                                            >
                                                                {t('appStorePage.install.portRange.exhaustedLink')}
                                                            </Link>
                                                            {t('appStorePage.install.portRange.exhaustedSuffix')}
                                                        </Alert>
                                                    ) : null}

                                                    {sharedInstallSettings.map(([key, value]) => (
                                                        <Box key={key}>
                                                            {(() => {
                                                                const isPortField = isPortSettingKey(key, { externalDatabase: isExternalDatabaseProfile })
                                                                // Port fields stay disabled while the platform assigns their ports, so a
                                                                // manual value can never race the suggestion response.
                                                                const isPortAllocationPending = isPortField && isPortSuggestionPending

                                                                return (
                                                                    <>
                                                                        <Typography sx={{ mb: 0.5, fontSize: 14, fontWeight: 400, color: palette.subtleText }}>{getInstallSettingLabel(key, t)}</Typography>
                                                                        <TextField
                                                                            disabled={isPortAllocationPending}
                                                                            error={Boolean(installFieldErrors.settings?.[key])}
                                                                            fullWidth
                                                                            inputRef={(element) => {
                                                                                installSettingInputRefs.current[key] = element
                                                                            }}
                                                                            size="small"
                                                                            type={key.endsWith('_PASSWORD_SET') ? 'password' : 'text'}
                                                                            value={value}
                                                                            onChange={(event) => {
                                                                                setInstallFieldErrors((currentValue) => ({
                                                                                    ...currentValue,
                                                                                    settings: currentValue.settings ? { ...currentValue.settings, [key]: undefined } : currentValue.settings,
                                                                                }))
                                                                                setInstallError(null)
                                                                                clearPortCheckState(key)
                                                                                if (selectedInstallProfile) {
                                                                                    setProfileInstallSettings((currentValue) => ({
                                                                                        ...currentValue,
                                                                                        [selectedInstallProfile]: {
                                                                                            ...(currentValue[selectedInstallProfile] ?? selectedProfileTemplateSettings),
                                                                                            [key]: event.target.value,
                                                                                        },
                                                                                    }))
                                                                                } else {
                                                                                    setInstallSettings((currentValue) => ({
                                                                                        ...currentValue,
                                                                                        [key]: event.target.value,
                                                                                    }))
                                                                                }
                                                                            }}
                                                                            placeholder={isPortAllocationPending ? t('appStorePage.install.portAllocating') : undefined}
                                                                            slotProps={{
                                                                                input: isPortField ? { endAdornment: renderPortCheckAdornment(key, value) } : undefined,
                                                                                htmlInput: key.toLowerCase().includes('port')
                                                                                    ? {
                                                                                        inputMode: 'numeric',
                                                                                        pattern: '[0-9]*',
                                                                                    }
                                                                                    : undefined,
                                                                            }}
                                                                            sx={{
                                                                                ...installDialogFieldSx,
                                                                                '& .MuiInputBase-input': {
                                                                                    ...appStoreControlTextSx,
                                                                                    color: palette.text,
                                                                                    WebkitTextFillColor: palette.text,
                                                                                },
                                                                            }}
                                                                        />
                                                                    </>
                                                                )
                                                            })()}
                                                        </Box>
                                                    ))}
                                                </>) : null}

                                            </Box>
                                        </Box>
                                    )}
                                </DialogContent>
                                {installPreparationPending ? <Box role="status" aria-label={t('appStorePage.installPreparation.loading')} sx={{ position: 'absolute', inset: 0, zIndex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 1.25, backgroundColor: palette.dialogBg }}>{showInstallPreparation ? <><CircularProgress size={24} /><Typography sx={{ fontSize: 14, color: palette.subtleText }}>{t('appStorePage.installPreparation.loading')}</Typography></> : null}</Box> : null}
                            </Box>
                            <DialogActions sx={{ px: 2.5, py: 1.25, flexShrink: 0, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.dialogBg }}>
                                {isInstallMode && installStep === 1 ? (
                                    <Button
                                        onClick={() => setInstallStep(0)}
                                        variant="text"
                                        sx={{ minWidth: 0, px: 0.75, mr: 1, fontSize: 13, color: palette.subtleText }}
                                    >
                                        {t('appStorePage.install.steps.previous')}
                                    </Button>
                                ) : null}
                                <Box sx={{ flex: 1 }} />
                                {!isInstallMode ? (
                                    <Button
                                        onClick={() => {
                                            setInstallStep(0)
                                            setIsInstallMode(true)
                                        }}
                                        variant="contained"
                                        sx={{ minWidth: 68, borderRadius: 0, boxShadow: 'none' }}
                                    >
                                        {t('appStorePage.actions.install')}
                                    </Button>
                                ) : installStep === 0 ? (
                                    <Button
                                        disabled={!installSelectionValid}
                                        onClick={() => {
                                            const normalized = normalizeInstallName(installName)
                                            if (!isInstallNameValid(normalized)) {
                                                setInstallFieldErrors((currentValue) => ({
                                                    ...currentValue,
                                                    appId: t('appStorePage.install.validation.appIdRequired'),
                                                }))
                                                appIdInputRef.current?.focus()
                                                return
                                            }
                                            setInstallFieldErrors((currentValue) => ({ ...currentValue, appId: undefined }))
                                            if (!registryAuthValid) {
                                                setInstallFieldErrors((currentValue) => ({
                                                    ...currentValue,
                                                    registryAuth: t('appStorePage.install.registryAuth.required'),
                                                }))
                                                setInstallError(t('appStorePage.install.registryAuth.required'))
                                                return
                                            }
                                            if (!getV3ExternalDatabaseSelections()) {
                                                return
                                            }
                                            if (isExternalDatabaseProfile) {
                                                const databaseErrors = getExternalDatabaseValidationErrors(
                                                    effectiveInstallSettings,
                                                    displayedProfileInstallSettings.map(([key]) => key),
                                                )
                                                if (Object.keys(databaseErrors).length > 0) {
                                                    setInstallFieldErrors((currentValue) => ({ ...currentValue, settings: databaseErrors }))
                                                    setInstallError(Object.values(databaseErrors)[0] ?? null)
                                                    installSettingInputRefs.current[Object.keys(databaseErrors)[0]]?.focus()
                                                    return
                                                }
                                            }
                                            if (!hasAccessStep) {
                                                void handleInstallSubmit()
                                                return
                                            }
                                            setIsPreparingDomains(true)
                                            void prepareServiceDomains(normalized).then(() => setInstallStep(1))
                                                .finally(() => setIsPreparingDomains(false))
                                        }}
                                        variant="contained"
                                        sx={{ minWidth: 68, borderRadius: 0, boxShadow: 'none' }}
                                    >
                                        {hasAccessStep ? t('appStorePage.install.steps.next') : t('appStorePage.actions.install')}
                                    </Button>
                                ) : (
                                    <>
                                        <Button
                                            disabled={isSubmittingInstall || installPreparationPending || imageCheckFailed || (selectedApp?.app_origin !== 'local' && areAppStoreAssetsUnavailable)}
                                            onClick={() => {
                                                if (isPrewarmActive) {
                                                    setInstallConfirmOpen(true)
                                                    return
                                                }
                                                void handleInstallSubmit()
                                            }}
                                            variant="contained"
                                            sx={{ minWidth: 68, borderRadius: 0, boxShadow: 'none' }}
                                        >
                                            {isSubmittingInstall ? t('appStorePage.install.submitting') : t('appStorePage.actions.install')}
                                        </Button>
                                    </>
                                )}
                            </DialogActions>
                        </>
                    ) : null}
                </AppStoreScopedOverlay>

                <AppStoreScopedOverlay
                    open={refreshConfirmOpen}
                    scopeRect={contentViewportRect}
                    onClose={() => setRefreshConfirmOpen(false)}
                    maxWidth={440}
                    verticalPlacement="top"
                    darkMode={isDarkMode}
                >
                    <DialogTitle sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.5, md: 1.75 }, flexShrink: 0, backgroundColor: palette.dialogBg }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5 }}>
                            <Typography sx={{ fontSize: 18, fontWeight: 600, lineHeight: 1.2, color: palette.text }}>
                                {t('appStorePage.actions.refreshConfirmTitle')}
                            </Typography>
                            <IconButton
                                color="inherit"
                                onClick={() => {
                                    setRefreshConfirmOpen(false)
                                }}
                                size="small"
                                sx={{
                                    width: 38,
                                    height: 38,
                                    color: palette.subtleText,
                                    borderRadius: '999px',
                                    backgroundColor: 'transparent',
                                    '&:hover': {
                                        backgroundColor: 'transparent',
                                        color: palette.text,
                                        opacity: 0.84,
                                    },
                                }}
                                title={t('appStorePage.actions.close')}
                            >
                                <CloseIcon />
                            </IconButton>
                        </Box>
                    </DialogTitle>
                    <DialogContent
                        dividers
                        sx={{
                            px: { xs: 2, md: 2.5 },
                            py: 2,
                            backgroundColor: palette.dialogBg,
                            '&.MuiDialogContent-dividers': {
                                borderTopColor: palette.border,
                                borderBottomColor: palette.border,
                            },
                        }}
                    >
                        <Box sx={{ display: 'grid', gap: 1.25 }}>
                            <Typography sx={{ fontSize: 14, color: palette.subtleText, lineHeight: 1.7 }}>
                                {t('appStorePage.actions.refreshConfirmMessage')}
                            </Typography>
                            {formattedFullSyncAt ? (
                                <Typography sx={{ fontSize: 13, color: palette.text, lineHeight: 1.6, fontWeight: 500 }}>
                                    {t('appStorePage.actions.lastSyncAt', { value: formattedFullSyncAt })}
                                </Typography>
                            ) : (
                                <Typography sx={{ fontSize: 13, color: palette.subtleText, lineHeight: 1.6 }}>
                                    {t('appStorePage.actions.syncNever')}
                                </Typography>
                            )}
                            {appStoreNotice ? (
                                <SurfaceNoticeAlert
                                    severity={appStoreNotice.severity}
                                    title={t(appStoreNotice.titleKey)}
                                    detail={appStoreNoticeContent}
                                    darkMode={isDarkMode}
                                />
                            ) : null}
                        </Box>
                    </DialogContent>
                    <DialogActions sx={{ px: 2.5, py: 1.5, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.dialogBg }}>
                        <Button
                            color="inherit"
                            onClick={() => setRefreshConfirmOpen(false)}
                            variant="contained"
                            sx={{
                                minWidth: 68,
                                backgroundColor: palette.actionBg,
                                color: palette.subtleText,
                                borderRadius: 0,
                                boxShadow: 'none',
                                '&:hover': { backgroundColor: palette.actionHover, boxShadow: 'none', color: palette.text },
                            }}
                        >
                            {t('appStorePage.actions.cancel')}
                        </Button>
                        <Button
                            variant="contained"
                            onClick={() => void executeRefreshStore()}
                            sx={{ minWidth: 92, borderRadius: 0, textTransform: 'none', boxShadow: 'none' }}
                        >
                            {t('appStorePage.actions.confirmRefresh')}
                        </Button>
                    </DialogActions>
                </AppStoreScopedOverlay>

                <AppStoreScopedOverlay
                    open={installConfirmOpen}
                    scopeRect={contentViewportRect}
                    onClose={() => setInstallConfirmOpen(false)}
                    maxWidth={460}
                    verticalPlacement="top"
                    darkMode={isDarkMode}
                >
                    <DialogTitle sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.5, md: 1.75 }, flexShrink: 0, backgroundColor: palette.dialogBg }}>
                        <Typography sx={{ fontSize: 18, fontWeight: 600, lineHeight: 1.2, color: palette.text }}>
                            {t('appStorePage.install.prewarm.installConfirmTitle')}
                        </Typography>
                    </DialogTitle>
                    <DialogContent
                        dividers
                        sx={{
                            px: { xs: 2, md: 2.5 },
                            py: 2,
                            backgroundColor: palette.dialogBg,
                            '&.MuiDialogContent-dividers': {
                                borderTopColor: palette.border,
                                borderBottomColor: palette.border,
                            },
                        }}
                    >
                        <Typography sx={{ fontSize: 14, color: palette.subtleText, lineHeight: 1.7, whiteSpace: 'pre-line' }}>
                            {t('appStorePage.install.prewarm.installConfirmMessage')}
                        </Typography>
                    </DialogContent>
                    <DialogActions sx={{ px: 2.5, py: 1.5, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.dialogBg }}>
                        <Button
                            color="inherit"
                            onClick={() => setInstallConfirmOpen(false)}
                            variant="contained"
                            sx={{
                                minWidth: 68,
                                backgroundColor: palette.actionBg,
                                color: palette.subtleText,
                                borderRadius: 0,
                                boxShadow: 'none',
                                '&:hover': { backgroundColor: palette.actionHover, boxShadow: 'none', color: palette.text },
                            }}
                        >
                            {t('appStorePage.actions.cancel')}
                        </Button>
                        <Button
                            variant="contained"
                            onClick={() => {
                                setInstallConfirmOpen(false)
                                void handleInstallSubmit()
                            }}
                            sx={{ minWidth: 92, borderRadius: 0, textTransform: 'none', boxShadow: 'none' }}
                        >
                            {t('appStorePage.install.prewarm.installConfirmProceed')}
                        </Button>
                    </DialogActions>
                </AppStoreScopedOverlay>
            </Box>

            <AppStoreScopedOverlay
                open={Boolean(domainWarningDomains)}
                scopeRect={contentViewportRect}
                onClose={() => setDomainWarningDomains(null)}
                maxWidth={460}
                verticalPlacement="top"
                darkMode={isDarkMode}
            >
                <DialogTitle sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.5, md: 1.75 }, flexShrink: 0, backgroundColor: palette.dialogBg }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5 }}>
                        <Typography sx={{ fontSize: 18, fontWeight: 600, lineHeight: 1.2, color: palette.text }}>
                            {t('appStorePage.install.domainWarningTitle')}
                        </Typography>
                        <IconButton
                            color="inherit"
                            onClick={() => setDomainWarningDomains(null)}
                            size="small"
                            sx={{ width: 34, height: 34, color: palette.subtleText, borderRadius: '999px', backgroundColor: 'transparent', '&:hover': { backgroundColor: 'transparent', color: palette.text, opacity: 0.84 } }}
                            title={t('appStorePage.actions.close')}
                            aria-label={t('appStorePage.actions.close')}
                        >
                            <CloseIcon />
                        </IconButton>
                    </Box>
                </DialogTitle>
                <DialogContent
                    dividers
                    sx={{
                        px: { xs: 2, md: 2.5 },
                        py: 2,
                        backgroundColor: palette.dialogBg,
                        '&.MuiDialogContent-dividers': {
                            borderTopColor: palette.border,
                            borderBottomColor: palette.border,
                        },
                    }}
                >
                    <Typography sx={{ fontSize: 14, color: palette.subtleText, lineHeight: 1.7, mb: 1 }}>
                        {t('appStorePage.install.domainWarningDescription')}
                    </Typography>
                    <Box component="ul" sx={{ m: 0, pl: 2.25 }}>
                        {(domainWarningDomains ?? []).map((item) => (
                            <Box component="li" key={item.domain} sx={{ fontSize: 13, color: palette.text, lineHeight: 1.9 }}>
                                {item.domain}
                                <Box component="span" sx={{ color: palette.subtleText }}>
                                    {' — '}
                                    {t(`appStorePage.install.domainCheck.${item.status}`)}
                                </Box>
                            </Box>
                        ))}
                    </Box>
                </DialogContent>
                <DialogActions sx={{ px: 2.5, py: 1.5, borderTop: `1px solid ${palette.border}`, backgroundColor: palette.dialogBg }}>
                    <Button
                        color="inherit"
                        onClick={() => setDomainWarningDomains(null)}
                        variant="contained"
                        sx={{
                            minWidth: 68,
                            backgroundColor: palette.actionBg,
                            color: palette.subtleText,
                            borderRadius: 0,
                            boxShadow: 'none',
                            '&:hover': { backgroundColor: palette.actionHover, boxShadow: 'none', color: palette.text },
                        }}
                    >
                        {t('appStorePage.install.domainWarningCancel')}
                    </Button>
                    <Button
                        variant="contained"
                        onClick={() => {
                            domainWarningAcceptedRef.current = true
                            setDomainWarningDomains(null)
                            void handleInstallSubmit()
                        }}
                        sx={{ minWidth: 92, borderRadius: 0, textTransform: 'none', boxShadow: 'none' }}
                    >
                        {t('appStorePage.install.domainWarningContinue')}
                    </Button>
                </DialogActions>
            </AppStoreScopedOverlay>

            <PrewarmResumeDialog
                open={prewarmResumeOpen}
                subject={selectedApp && selectedVersion ? `${selectedApp.key} ${selectedVersion}` : ''}
                scopeRect={contentViewportRect}
                darkMode={isDarkMode}
                onClose={() => setPrewarmResumeOpen(false)}
                onConfirm={() => {
                    setPrewarmResumeOpen(false)
                    void handleImagePrewarm()
                }}
            />

            <AiAssistantDrawer
                open={aiDrawerOpen}
                onClose={() => setAiDrawerOpen(false)}
                scope="appstore"
                query={searchValue}
            />

            <SurfaceFeedbackToast
                key={installToastRevision}
                message={installToastMessage}
                onClose={() => {
                    setInstallFeedback(null)
                    setInstallError(null)
                }}
                open={installToastActive}
                scope="content"
                scopeRect={contentViewportRect}
                severity={installToastSeverity}
                darkMode={isDarkMode}
            />

            <SurfaceFeedbackToast
                message={refreshToastMessage}
                onClose={() => setRefreshFeedback(null)}
                open={refreshToastActive}
                scope="content"
                scopeRect={contentViewportRect}
                severity={refreshToastSeverity}
                darkMode={isDarkMode}
            />
        </>
    )
}