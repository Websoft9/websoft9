import { Alert, Box, Button, CircularProgress, IconButton, Menu, MenuItem, Portal, Radio, Switch, Tooltip, Typography } from '@mui/material'
import { Check, EllipsisVertical, Globe, House, Info, KeyRound, Network, Pencil, Plug, ShieldCheck, ShieldOff, Unplug, X } from 'lucide-react'
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { SurfaceDialog, SurfaceFeedbackToast } from '../../shared/design-system/standard-surfaces'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { useConnectionUnavailable } from '../../shared/connection/connection-provider'
import { isPlatformUnavailableError, isRequestAbortError, resolveApiErrorMessage } from '../../shared/lib/api-error'
import { checkPortAvailability, recommendPortForGroup, type PortProtocol } from '../app-store/app-store-ports'
import { checkDomains, domainRecommendationBase, domainRecommendationCandidates, firstAvailableDomain, type DomainCheckResult } from '../app-store/domain-check'
import { DomainCheckIndicator } from '../app-store/domain-check-indicator'
import { useMyAppAccess } from './use-my-app-access'
import { formatDatabaseEndpoint, resolveEndpointFromCandidates } from './database-endpoint'
import { MyAppCredentials } from './my-app-credentials'
import { IconCopy, IconEye, IconEyeOff } from './my-app-credential-icons'

const squareTooltipSlotProps = { tooltip: { sx: { borderRadius: 0 } } }

type ContentScopeRect = {
    top: number
    left: number
    width: number
    height: number
}

type MyAppAccessPanelProps = {
    appId: string
    appName?: string | null
    showAccessTables?: boolean
    databaseOnly?: boolean
    env?: Record<string, string>
    isComposeApp: boolean
    onUpdated: () => Promise<void> | void
    scopeRect?: ContentScopeRect | null
    isDarkMode?: boolean
}

type AccessFeedback = {
    severity: 'success' | 'error' | 'warning'
    message: string
}

type PortUpdateItem = {
    service: string
    container_port: number
    protocol: 'tcp' | 'udp'
    mapped_port: number | null
}

type PortConfirmSummary = {
    key: string
    service: string
    containerPort: number | null
    protocol: string
    usage: string
    before: string | null
    after: string | null
}

type AccountEntry = {
    key: string
    value: string
    isPassword: boolean
}

type NonWebConnectionEntry = {
    key: string
    title: string
    host: string
    port: string
    address: string
}

function IconDelete() {
    return <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M6 7h12l-1 14H7L6 7zm3-3h6l1 2h4v2H4V6h4l1-2z" /></svg>
}

function IconPlus() {
    return <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z" /></svg>
}

function IconOpenLink() {
    return <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M14 3h7v7h-2V6.41l-9.29 9.3-1.42-1.42 9.3-9.29H14V3z" /><path d="M5 5h6v2H7v10h10v-4h2v6H5V5z" /></svg>
}

function IconCertExisting() {
    return <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M19 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2zm0 16H5V5h14v14z" /><path d="M7 7h10v2H7zm0 4h10v2H7zm0 4h6v2H7z" /></svg>
}
function IconUploadFile() {
    return <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M5 20h14v-2H5v2zm7-18-5.5 5.5 1.41 1.41L11 6.83V16h2V6.83l3.09 3.08 1.41-1.41L12 2z" /></svg>
}

function IconSslShield() {
    return <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M12 2 4 5v6c0 5.25 3.4 10.16 8 11.78 4.6-1.62 8-6.53 8-11.78V5l-8-3zm-1.1 12.2-2.8-2.8 1.4-1.4 1.4 1.39 3.6-3.59 1.4 1.41-5 4.99z" /></svg>
}

function IconEdit() {
    return <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z" /></svg>
}

function isDomainBindingValue(value: string) {
    const trimmed = value.trim().toLowerCase()
    if (!trimmed) return false
    if (trimmed.includes('://') || trimmed.includes('/') || trimmed.includes(' ')) return false
    if (trimmed.length > 253 || trimmed.endsWith('.')) return false
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(trimmed)) return false
    if (trimmed.includes(':')) return false
    const labels = trimmed.split('.')
    if (labels.length < 2) return false
    if (labels.some((label) => !label || label.length > 63 || label.startsWith('-') || label.endsWith('-') || !/^[a-z0-9-]+$/i.test(label))) {
        return false
    }
    const topLevelLabel = labels[labels.length - 1]
    if (!/^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$/i.test(topLevelLabel)) return false
    return true
}

function normalizeConfiguredHost(value?: string | null) {
    const trimmed = value?.trim()
    if (!trimmed) return null
    const withoutScheme = trimmed.replace(/^[a-z]+:\/\//i, '')
    const firstSegment = withoutScheme.split('/')[0] ?? ''
    if (!firstSegment) return null
    if (/^\[[^\]]+\](?::\d+)?$/.test(firstSegment)) {
        return firstSegment.replace(/^\[|\](?::\d+)?$/g, '')
    }
    const lastColonIndex = firstSegment.lastIndexOf(':')
    if (lastColonIndex > -1 && /^\d+$/.test(firstSegment.slice(lastColonIndex + 1))) {
        return firstSegment.slice(0, lastColonIndex)
    }
    return firstSegment
}

function isTruthySetting(value: string | undefined) {
    if (!value) return false
    return !['0', 'false', 'no', 'off', 'none'].includes(value.trim().toLowerCase())
}

function IconEntryApp() {
    return <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M4 5h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-5l-3 3-3-3H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zm0 2v9h6.83L12 17.17 13.17 16H20V7H4z" /></svg>
}

function IconEntryAdmin() {
    return <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 1 4 5v6c0 5.25 3.4 10.16 8 11.78 4.6-1.62 8-6.53 8-11.78V5l-8-4zm0 3.18L18 7v4c0 3.9-2.4 7.54-6 9-3.6-1.46-6-5.1-6-9V7l6-2.82zM11 8h2v5h-2zm0 6h2v2h-2z" /></svg>
}

function IconEntryEmpty() {
    return <svg viewBox="0 0 24 24" width="28" height="28" fill="currentColor"><path d="M10 3h4v4h5a2 2 0 0 1 2 2v7h-2V9h-4v4H9V9H5v10h7v2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h5V3zm1 1v3h2V4h-2zm7 14 3 3-1.4 1.4L17 19.8l-2.6 2.6L13 21l3-3-3-3 1.4-1.4L17 16.2l2.6-2.6L21 15l-3 3z" /></svg>
}

function getOrdinal(day: number): string {
    if (day >= 11 && day <= 13) return 'th'
    const last = day % 10
    if (last === 1) return 'st'
    if (last === 2) return 'nd'
    if (last === 3) return 'rd'
    return 'th'
}

function formatExpiryDate(isoString: string, locale: string): string {
    const date = new Date(isoString)
    if (isNaN(date.getTime())) return ''
    const isZh = String(locale || '').toLowerCase().startsWith('zh')
    if (isZh) {
        // Let Intl produce the locale date pattern instead of spelling it out here.
        return new Intl.DateTimeFormat(locale || undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
    }
    const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
    const day = date.getDate()
    const month = months[date.getMonth()] ?? ''
    const year = date.getFullYear()
    let hours = date.getHours()
    const ampm = hours >= 12 ? 'PM' : 'AM'
    hours = hours % 12 || 12
    const minutes = String(date.getMinutes()).padStart(2, '0')
    return `${day}${getOrdinal(day)} ${month} ${year}, ${hours}:${minutes} ${ampm}`
}

function formatCertificateLabel(
    certificate: { nice_name?: string | null; domain_names?: string[]; provider?: string | null; expires_on?: string | null } | null | undefined,
    locale: string,
    t: (key: string, options?: Record<string, unknown>) => string,
) {
    if (!certificate) return ''
    const name = certificate.nice_name?.trim() || certificate.domain_names?.join(', ') || certificate.provider?.trim() || ''
    if (!name) return ''
    if (certificate.expires_on) {
        const expiryLabel = formatExpiryDate(certificate.expires_on, locale)
        if (expiryLabel) {
            return t('myAppsDetailPage.accessPanel.certificateExpires', { name, expires: expiryLabel })
        }
    }
    return name
}

function formatAccountLabel(key: string, t: (key: string) => string) {
    if (key.toLowerCase().includes('user')) return t('myAppsDetailPage.accessPanel.username')
    if (key.toLowerCase().includes('pass')) return t('myAppsDetailPage.accessPanel.password')
    return key
}

async function copyTextWithFallback(value: string) {
    if (navigator.clipboard?.writeText) {
        const written = await navigator.clipboard.writeText(value).then(() => true, () => false)
        if (written) return
    }
    const activeElement = document.activeElement
    const container = activeElement?.closest('.MuiMenu-paper, [role="dialog"]') ?? document.body
    const input = document.createElement('textarea')
    input.value = value
    input.readOnly = true
    input.style.position = 'fixed'
    input.style.inset = '0 auto auto 0'
    input.style.opacity = '0'
    input.style.pointerEvents = 'none'
    container.appendChild(input)
    try {
        input.focus({ preventScroll: true })
        input.select()
        if (document.activeElement !== input || input.selectionStart !== 0 || input.selectionEnd !== value.length ||
            !document.execCommand('copy')) throw new Error('Copy failed')
    } finally {
        input.remove()
        if (activeElement instanceof HTMLElement) activeElement.focus({ preventScroll: true })
    }
}

async function parseJsonError(response: Response, fallbackMessage: string) {
    try {
        const payload = await response.json() as { code?: string; details?: string; message?: string }
        return resolveApiErrorMessage(payload, fallbackMessage)
    } catch {
        return fallbackMessage
    }
}

function getCandidateKey(forwardHost?: string | null, forwardPort?: number | null) {
    if (!forwardHost || !forwardPort) return ''
    return `${forwardHost}:${forwardPort}`
}

function getPublishedPort(candidatePorts: string[], targetPort: number | undefined | null) {
    if (!targetPort) return ''
    for (const pair of candidatePorts) {
        const [publicPort, privatePort] = pair.split(':')
        if (Number(privatePort) === targetPort) {
            return publicPort || ''
        }
    }
    return ''
}

function getConnectionTitle(t: (key: string, options?: Record<string, unknown>) => string) {
    return t('myAppsDetailPage.accessPanel.serviceConnectionTitle')
}

const PROTOCOL_LABELS: Record<string, string> = {
    http: 'HTTP', https: 'HTTPS', ws: 'WS', wss: 'WSS', ssh: 'SSH',
    postgresql: 'PostgreSQL', mysql: 'MySQL', mongodb: 'MongoDB', redis: 'Redis',
    mssql: 'SQL Server', oracle: 'Oracle', bolt: 'Bolt', rethinkdb: 'RethinkDB',
    grpc: 'gRPC', kafka: 'Kafka', amqp: 'AMQP', openwire: 'OpenWire', stomp: 'STOMP',
}

const CONNECTION_URI_SCHEMES: Record<string, string> = {
    postgresql: 'postgresql', mysql: 'mysql', mongodb: 'mongodb', redis: 'redis',
    mssql: 'mssql', amqp: 'amqp', stomp: 'stomp', bolt: 'bolt',
}

function protocolLabel(scheme?: string | null) {
    const key = (scheme ?? '').trim().toLowerCase()
    if (!key) return ''
    return PROTOCOL_LABELS[key] ?? scheme!.trim()
}

function connectionUriScheme(scheme?: string | null) {
    return CONNECTION_URI_SCHEMES[(scheme ?? '').trim().toLowerCase()] ?? ''
}

function formatConnectionAddress(scheme: string | null | undefined, address: string) {
    const prefix = connectionUriScheme(scheme)
    return prefix ? `${prefix}://${address}` : address
}

function buildSshCommand(address: string, appName?: string | null) {
    const value = address.trim()
    if (!value) return null
    let host = ''
    let port = ''
    if (value.startsWith('[')) {
        const end = value.indexOf(']')
        if (end < 0 || !value.slice(end + 1).startsWith(':')) return null
        host = value.slice(1, end)
        port = value.slice(end + 2)
    } else {
        const separator = value.lastIndexOf(':')
        if (separator <= 0) return null
        host = value.slice(0, separator)
        port = value.slice(separator + 1)
    }
    if (!host || !/^\d+$/.test(port)) return null
    const user = ['gitea', 'gitlab', 'jihu'].includes((appName ?? '').toLowerCase()) ? 'git' : ''
    const target = user ? `${user}@${host}` : host
    return Number(port) === 22 ? `ssh ${target}` : `ssh -p ${port} ${target}`
}

export function MyAppAccessPanel({ appId, appName, showAccessTables = false, databaseOnly = false, env, isComposeApp, onUpdated, scopeRect, isDarkMode = false }: MyAppAccessPanelProps) {
    const { t, i18n } = useTranslation('shell')
    const isConnectionUnavailable = useConnectionUnavailable()
    const palette = getSurfacePalette(isDarkMode)
    const accessDialogHintSx = {
        display: 'flex', alignItems: 'flex-start', gap: 0.75,
    } as const
    const accessDialogHintTextSx = { fontSize: 13, lineHeight: 1.55, color: palette.subtleText, overflowWrap: 'anywhere' } as const
    const [selectedProxyId, setSelectedProxyId] = useState<number | null>(null)
    const [selectedDomainName, setSelectedDomainName] = useState<string | null>(null)
    const [selectedCandidateKey, setSelectedCandidateKey] = useState('')
    const [selectedContainerName, setSelectedContainerName] = useState('')
    const [selectedTargetPort, setSelectedTargetPort] = useState('')
    const [selectedScheme, setSelectedScheme] = useState<'http' | 'https'>('http')
    const [certificateEmail, setCertificateEmail] = useState('')
    const [customCertName, setCustomCertName] = useState('')
    const [customCertKeyPem, setCustomCertKeyPem] = useState('')
    const [customCertPem, setCustomCertPem] = useState('')
    const [customCertIntermediate, setCustomCertIntermediate] = useState('')
    const [isCustomCertNameAuto, setIsCustomCertNameAuto] = useState(true)
    const [isBindDialogOpen, setIsBindDialogOpen] = useState(false)
    const [bindDialogProxyId, setBindDialogProxyId] = useState<number | null>(null)
    const [entryMenu, setEntryMenu] = useState<{
        anchor: HTMLElement
        address: string
        url?: string
        directUrl?: string | null
        internalAddress?: string | null
        sshCommand?: string | null
    } | null>(null)
    const [bindDialogTarget, setBindDialogTarget] = useState<{ service: string; container_port: number; updatesEnvironment?: boolean } | null>(null)
    const [bindDialogDomains, setBindDialogDomains] = useState<string[]>([])
    const [bindDialogInitialDomainCount, setBindDialogInitialDomainCount] = useState(0)
    const [bindDialogDomainDraft, setBindDialogDomainInput] = useState<string>()
    const [bindRecommendation, setBindRecommendation] = useState<{ key: string; host: string | null } | null>(null)
    const [bindWildcardDomain, setBindWildcardDomain] = useState('')
    const [bindDomainChecks, setBindDomainChecks] = useState<{ key: string; results: DomainCheckResult } | null>(null)
    const [bindCheckRefresh, setBindCheckRefresh] = useState(0)
    const [bindDialogCertId, setBindDialogCertId] = useState<number | null>(null)
    const [bindDialogCertAction, setBindDialogCertAction] = useState<'letsencrypt' | 'upload' | 'existing'>('letsencrypt')
    const [bindDialogDomainInputError, setBindDialogDomainInputError] = useState<string | null>(null)
    const [bindDialogSslEnabled, setBindDialogSslEnabled] = useState(false)
    const [bindDialogForceHttps, setBindDialogForceHttps] = useState(false)
    const [isBindDialogSubmitting, setIsBindDialogSubmitting] = useState(false)
    const [isDeleting, setIsDeleting] = useState(false)
    const [isRootUrlSubmitting, setIsRootUrlSubmitting] = useState(false)
    const [pendingRootDomain, setPendingRootDomain] = useState<string | null>(null)
    const [rootUrlDialogError, setRootUrlDialogError] = useState<string | null>(null)
    const [submittingRootDomain, setSubmittingRootDomain] = useState<string | null>(null)
    const [feedback, setFeedback] = useState<AccessFeedback | null>(null)
    const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)
    const [deleteFallbackChoice, setDeleteFallback] = useState<'internal' | 'publish' | null>(null)
    const [deleteReplacementDomain, setDeleteReplacementDomain] = useState<string | null>(null)
    const [deleteDialogError, setDeleteDialogError] = useState<string | null>(null)
    const [showCredentialsDialog, setShowCredentialsDialog] = useState(false)
    const [credentialsDialogRoles, setCredentialsDialogRoles] = useState<string[] | null>(null)
    const [visibleCredKeys, setVisibleCredKeys] = useState<Set<string>>(new Set())
    const customCertKeyFileRef = useRef<HTMLInputElement | null>(null)
    const customCertPemFileRef = useRef<HTMLInputElement | null>(null)
    const customCertIntermediateFileRef = useRef<HTMLInputElement | null>(null)
    const certSectionRef = useRef<HTMLDivElement | null>(null)
    const focusCertAfterOpenRef = useRef(false)
    const { data, error, isLoading, refetch } = useMyAppAccess(appId)
    const proxyHosts = data?.proxy_hosts ?? []
    const serviceGroups = data?.service_groups ?? []
    type AccessResultRow = {
        key: string
        group: (typeof serviceGroups)[number]
        entry: (typeof serviceGroups)[number]['entries'][number] | null
        entryLabel: string | null
        address: string | null
        network: 'external' | 'internal' | null
        internalAddress: string | null
        scheme: string | null
        sshCommand: string | null
    }
    const rootUrlGroup = (domain: string) => serviceGroups.find(group =>
        group.can_set_primary_domain &&
        group.bindings.some(binding => binding.enabled !== false && binding.domain_names.includes(domain)))
    const pendingRootGroup = pendingRootDomain ? rootUrlGroup(pendingRootDomain) : undefined
    const showRootImpact = !pendingRootGroup?.can_set_primary_domain || pendingRootGroup.domain_updates_environment
    const recommendationGroups = serviceGroups.filter(group => group.container_port != null).map(group => {
        const id = `${group.service}:${group.container_port}/${group.protocol}`
        return { id, usage: group.usage?.trim() || group.roles[0] || id }
    })
    const bindTargetId = bindDialogTarget && `${bindDialogTarget.service}:${bindDialogTarget.container_port}/tcp`
    const bindName = domainRecommendationBase(appName || appId,
        recommendationGroups.find(group => group.id === bindTargetId), recommendationGroups)
    const bindDomainSuffix = bindWildcardDomain ? `.${bindWildcardDomain}` : ''
    const occupiedBindDomains = new Set([...proxyHosts, ...serviceGroups.flatMap(group => group.bindings)]
        .filter(binding => binding.proxy_id !== bindDialogProxyId)
        .flatMap(binding => binding.domain_names.map(domain => domain.toLowerCase())))
    const recommendationKey = bindDomainSuffix && bindDialogProxyId === null
        ? domainRecommendationCandidates(bindName, bindDomainSuffix, occupiedBindDomains).join(',') : ''
    const recommendedBindDomain = bindRecommendation?.key === recommendationKey ? bindRecommendation.host : null
    const bindDialogDomainInput = bindDialogDomainDraft ?? recommendedBindDomain ?? ''
    useEffect(() => {
        if (!isBindDialogOpen || !recommendationKey || isBindDialogSubmitting) return
        let cancelled = false
        void firstAvailableDomain(recommendationKey.split(',')).catch(() => null).then(host => {
            if (!cancelled) setBindRecommendation({ key: recommendationKey, host })
        })
        return () => { cancelled = true }
    }, [isBindDialogOpen, isBindDialogSubmitting, recommendationKey])
    const bindDomainHasSuffix = Boolean(bindDomainSuffix) && bindDialogDomainInput.toLowerCase().endsWith(bindDomainSuffix.toLowerCase())
    const bindCheckKey = [...new Set([...bindDialogDomains, bindDialogDomainInput]
        .map(domain => domain.trim().toLowerCase()).filter(isDomainBindingValue))].join(',')
    const renderBindDomainStatus = (value: string, inline = false) => {
        const domain = value.trim().toLowerCase()
        if (!domain) return null
        const status = !isDomainBindingValue(domain) ? 'invalid' : occupiedBindDomains.has(domain) ? 'conflict'
            : bindDomainChecks?.key === bindCheckKey ? bindDomainChecks.results[domain]?.status ?? 'skipped' : 'checking'
        return <DomainCheckIndicator status={status} inline={inline} onCheck={() => {
            if (!isDomainBindingValue(domain)) return
            setBindDomainChecks(null)
            setBindCheckRefresh(count => count + 1)
        }} />
    }
    useEffect(() => {
        if (!isBindDialogOpen || !bindCheckKey) return
        let cancelled = false
        const timeout = window.setTimeout(() => {
            void checkDomains(bindCheckKey.split(','), window.location.hostname, { excludeProxyId: bindDialogProxyId, fresh: bindCheckRefresh > 0 })
                .catch((): DomainCheckResult => ({})).then(results => {
                    if (!cancelled) setBindDomainChecks({ key: bindCheckKey, results })
                })
        }, 300)
        return () => { cancelled = true; window.clearTimeout(timeout) }
    }, [bindDialogProxyId, bindCheckKey, bindCheckRefresh, isBindDialogOpen])
    const currentProxyHost = selectedProxyId === null ? (proxyHosts[0] ?? null) : (
        proxyHosts.find(host => host.proxy_id === selectedProxyId)
        ?? serviceGroups.flatMap(group => group.bindings).find(host => host.proxy_id === selectedProxyId)
        ?? null
    )
    const currentProfile = data?.profile
    useEffect(() => {
        if (!isBindDialogOpen || bindDialogProxyId !== null) return
        const controller = new AbortController()
        void fetch('/api/settings/domain', { credentials: 'include', signal: controller.signal })
            .then(response => response.ok ? response.json() : null)
            .then(settings => {
                if (!controller.signal.aborted) setBindWildcardDomain(settings?.wildcard_domain?.trim().replace(/^\*?\./, '') ?? '')
            })
            .catch(() => {
                if (!controller.signal.aborted) setBindWildcardDomain('')
            })
        return () => controller.abort()
    }, [isBindDialogOpen, bindDialogProxyId, appId])
    const canOpenCredentials = Boolean(data?.credentials?.length || data?.cli_commands?.length)
    const renderCredentialsTrigger = (roles?: string[]) => <button type="button" className="myapps-access-cred-link" aria-haspopup="dialog"
        aria-label={t('myAppsDetailPage.accessPanel.openCredentials')} title={t('myAppsDetailPage.accessPanel.openCredentials')}
        onClick={() => {
            setCredentialsDialogRoles(roles?.length ? roles : null)
            setShowCredentialsDialog(true)
        }}>{t('myAppsDetailPage.accessPanel.viewCredentials')}</button>
    const dialogCredentialRoles = credentialsDialogRoles ?? []
    const dialogCredentials = data?.credentials?.filter(credential =>
        !dialogCredentialRoles.length || !credential.roles?.length
        || credential.roles.some(role => dialogCredentialRoles.includes(role))) ?? []
    const initialCredentials = dialogCredentials.filter(credential => credential.kind === 'initial')
    const loginCredentials = dialogCredentials.filter(credential => credential.kind !== 'initial')
    const hasRoleCredentials = (role: string) => (data?.credentials ?? []).some(
        credential => !credential.roles?.length || credential.roles.includes(role))
    const credentialNote = (items: Array<{ note?: string | null }>) => {
        const notes = [...new Set(items.map(item => item.note).filter((note): note is string => Boolean(note)))]
        return notes.length ? notes.join(' ') : null
    }
    const deletingGroup = showAccessTables && showDeleteConfirm && selectedDomainName === null
        ? serviceGroups.find(group => group.bindings.some(host => host.proxy_id === currentProxyHost?.proxy_id))
        : undefined
    const replacementBinding = deletingGroup?.bindings.find(binding => binding.proxy_id !== currentProxyHost?.proxy_id
        && binding.enabled !== false && binding.domain_names.length > 0)
    const replacementDirectUrl = deletingGroup?.entries.find(entry => entry.direct_url)?.direct_url
    const replacementUrl = replacementBinding
        ? `${replacementBinding.certificate_id ? 'https' : 'http'}://${replacementBinding.domain_names[0]}`
        : replacementDirectUrl && new URL(replacementDirectUrl).origin
    const needsDeleteFallback = Boolean(deletingGroup && !replacementUrl && !deletingGroup.mapped_port && !deletingGroup.configured_port)
    const canPublishDeleteFallback = needsDeleteFallback && Boolean(deletingGroup?.domain_scheme)
    const deleteFallback = deleteFallbackChoice ?? (canPublishDeleteFallback ? 'publish' : null)
    const deletingRootBinding = Boolean(deletingGroup?.primary_domain
        && (deletingGroup.can_set_primary_domain || deletingGroup.domain_updates_environment)
        && currentProxyHost?.domain_names.includes(deletingGroup.primary_domain))
    const replacementOptions = deletingRootBinding ? (deletingGroup?.bindings ?? []).flatMap(binding =>
        binding.proxy_id === currentProxyHost?.proxy_id || binding.enabled === false ? [] : binding.domain_names.map(domain => ({
            domain, url: `${binding.certificate_id ? 'https' : 'http'}://${domain}`,
        }))) : []
    const selectedReplacementDomain = deleteReplacementDomain ?? replacementOptions[0]?.domain
    const deleteImpact = deletingRootBinding && replacementUrl && replacementOptions.length === 1
        ? t('myAppsDetailPage.accessPanel.deleteRootUrlReplacement', { url: replacementOptions[0]?.url ?? replacementUrl })
        : null
    const deleteChoiceGroupSx = { mt: 1.75, border: 0, p: 0, mx: 0, minWidth: 0 } as const
    const deleteChoiceTitleSx = { ...accessDialogHintTextSx, p: 0, mb: 0.5 } as const
    const deleteChoiceLabelSx = { ...accessDialogHintTextSx, minWidth: 0, lineHeight: '24px', color: palette.text } as const
    const deleteChoiceRowSx = (selected: boolean) => ({
        display: 'flex', alignItems: 'flex-start', gap: 1, px: 1.25, py: 0.75,
        cursor: isDeleting ? 'default' : 'pointer',
        borderLeft: `3px solid ${selected ? palette.accent : 'transparent'}`,
        borderBottom: `1px solid ${palette.divider}`,
        '&:first-of-type': { borderTop: `1px solid ${palette.divider}` },
        backgroundColor: selected ? palette.accentSoft : 'transparent',
        ...(!isDeleting && { '&:hover': { backgroundColor: selected ? palette.accentSoft : palette.panelHover } }),
    })
    const deleteChoiceRadioSx = { p: 0.25, flexShrink: 0, color: palette.subtleText } as const
    const deleteRebuildHint = deletingRootBinding && deletingGroup?.domain_updates_environment && replacementOptions.length > 0
        ? t('myAppsDetailPage.accessPanel.rootUrlRedeployHint')
        : null
    const serviceGroupRows = (() => {
        const order: string[] = []
        const grouped = new Map<string, typeof serviceGroups>()
        serviceGroups.forEach(group => {
            if (!grouped.has(group.service)) {
                grouped.set(group.service, [])
                order.push(group.service)
            }
            grouped.get(group.service)!.push(group)
        })
        return order.map(service => grouped.get(service)!)
    })()
    const [portDraft, setPortDraft] = useState<Record<string, string | null>>({})
    const [portApplied, setPortApplied] = useState<Record<string, string | null>>({})
    const portDraftRef = useRef(portDraft)
    const portAppliedRef = useRef(portApplied)
    portDraftRef.current = portDraft
    portAppliedRef.current = portApplied
    const [portEditing, setPortEditing] = useState(false)
    const [isPortSaving, setIsPortSaving] = useState(false)
    const [showPortSaveConfirm, setShowPortSaveConfirm] = useState(false)
    const [portConfirmSummary, setPortConfirmSummary] = useState<PortConfirmSummary[]>([])
    const [portSaveError, setPortSaveError] = useState<string | null>(null)
    const portHeaderRef = useRef<HTMLTableCellElement | null>(null)
    const portTableRef = useRef<HTMLTableElement | null>(null)
    const [portFloatingBar, setPortFloatingBar] = useState<{ left: number; top: number } | null>(null)
    const [portCheckStates, setPortCheckStates] = useState<Record<string, { status: 'idle' | 'checking' | 'available' | 'occupied' | 'failed'; message?: string }>>({})
    const portCheckTimers = useRef<Record<string, number>>({})
    const portCheckSequences = useRef<Record<string, number>>({})
    const editablePorts = serviceGroups.filter(group => group.container_port != null)
    const portKey = (group: typeof serviceGroups[number]) => `${group.service}:${group.container_port}/${group.protocol}`
    const isValidPort = (port: string) => /^\d{1,5}$/.test(port) && Number(port) >= 1 && Number(port) <= 65535
    const serverPort = (group: typeof serviceGroups[number]) => {
        const port = group.configured_port ?? group.mapped_port
        return port == null ? null : String(port)
    }
    const originalPort = (group: typeof serviceGroups[number]) => {
        const key = portKey(group)
        return Object.hasOwn(portApplied, key) ? portApplied[key] : serverPort(group)
    }
    const displayedPort = (group: typeof serviceGroups[number]) => {
        const key = portKey(group)
        return Object.hasOwn(portDraft, key) ? portDraft[key] : originalPort(group)
    }
    const displayedPortFromRefs = (group: typeof serviceGroups[number]) => {
        const key = portKey(group)
        const applied = Object.hasOwn(portAppliedRef.current, key) ? portAppliedRef.current[key] : serverPort(group)
        return Object.hasOwn(portDraftRef.current, key) ? portDraftRef.current[key] : applied
    }
    const portChangeCount = editablePorts.filter(group => displayedPort(group) !== originalPort(group)).length
    const hasPortChanges = portChangeCount > 0
    const isPortEditing = portEditing || hasPortChanges
    const portValidationErrors = (() => {
        const errors: Record<string, string> = {}
        const claims = new Map<string, string>()
        editablePorts.forEach(group => {
            const key = portKey(group)
            const draft = displayedPort(group)
            if (draft === null) return
            const value = draft.trim()
            if (!isValidPort(value)) {
                errors[key] = value ? t('appStorePage.install.portCheck.invalid') : t('appStorePage.install.portCheck.required')
                return
            }
            const claim = `${Number(value)}/${group.protocol}`
            const previous = claims.get(claim)
            if (previous) {
                errors[key] = t('appStorePage.install.portCheck.duplicate')
                if (!errors[previous]) errors[previous] = t('appStorePage.install.portCheck.duplicate')
                return
            }
            claims.set(claim, key)
            const check = portCheckStates[key]
            if (check?.status === 'occupied' || check?.status === 'failed') {
                errors[key] = check.message || t('appStorePage.install.portCheck.failed')
            }
        })
        return errors
    })()
    const portHasChecking = editablePorts.some(group => portCheckStates[portKey(group)]?.status === 'checking')
    const canSavePortChanges = hasPortChanges && !portHasChecking && Object.keys(portValidationErrors).length === 0
    const portConfirmSummaries = editablePorts.flatMap((group): PortConfirmSummary[] => {
        const original = originalPort(group)
        const current = displayedPort(group)
        if (original === current) return []
        const normalize = (value: string | null) => value === null ? null : isValidPort(value) ? String(Number(value)) : value
        const before = normalize(original)
        const after = normalize(current)
        if (before === after) return []
        return [{
            key: portKey(group),
            service: group.service,
            containerPort: group.container_port,
            protocol: group.protocol,
            usage: group.usage?.trim() || group.roles.join(' · '),
            before,
            after,
        }]
    })
    const clearPortCheck = (key: string) => {
        window.clearTimeout(portCheckTimers.current[key])
        portCheckSequences.current[key] = (portCheckSequences.current[key] ?? 0) + 1
        setPortCheckStates(previous => {
            if (!Object.hasOwn(previous, key)) return previous
            const next = { ...previous }
            delete next[key]
            return next
        })
    }
    const normalizedProtocol = (protocol: string): PortProtocol => protocol === 'udp' ? 'udp' : 'tcp'
    const schedulePortCheck = (key: string, value: string, protocol: string) => {
        window.clearTimeout(portCheckTimers.current[key])
        const sequence = (portCheckSequences.current[key] ?? 0) + 1
        portCheckSequences.current[key] = sequence
        const checkProtocol = normalizedProtocol(protocol)
        if (!isValidPort(value)) {
            setPortCheckStates(previous => ({ ...previous, [key]: { status: 'idle' } }))
            return
        }
        const ownPorts = new Set(editablePorts
            .filter(group => normalizedProtocol(group.protocol) === checkProtocol)
            .map(group => originalPort(group))
            .filter((port): port is string => port !== null)
            .map(port => String(Number(port))))
        if (ownPorts.has(String(Number(value)))) {
            setPortCheckStates(previous => ({ ...previous, [key]: { status: 'available' } }))
            return
        }
        setPortCheckStates(previous => ({ ...previous, [key]: { status: 'checking' } }))
        portCheckTimers.current[key] = window.setTimeout(() => {
            void checkPortAvailability(Number(value), checkProtocol)
                .then(result => {
                    if (portCheckSequences.current[key] !== sequence) return
                    if (result.available) {
                        setPortCheckStates(previous => ({ ...previous, [key]: { status: 'available' } }))
                    } else {
                        setPortCheckStates(previous => ({
                            ...previous,
                            [key]: {
                                status: 'occupied',
                                message: t('appStorePage.install.portCheck.occupied', { port: Number(value) }),
                            },
                        }))
                    }
                })
                .catch(() => {
                    if (portCheckSequences.current[key] !== sequence) return
                    setPortCheckStates(previous => ({
                        ...previous,
                        [key]: { status: 'failed', message: t('appStorePage.install.portCheck.failed') },
                    }))
                })
        }, 320)
    }
    const setDraftPort = (key: string, value: string | null) => {
        portDraftRef.current = { ...portDraftRef.current, [key]: value }
        setPortDraft(previous => ({ ...previous, [key]: value }))
    }
    const changePort = (group: typeof serviceGroups[number], rawValue: string) => {
        const key = portKey(group)
        const value = rawValue.replace(/\D/g, '').slice(0, 5)
        setDraftPort(key, value)
        if (value) schedulePortCheck(key, value, group.protocol)
        else clearPortCheck(key)
    }
    const togglePort = (group: typeof serviceGroups[number]) => {
        const key = portKey(group)
        const current = displayedPort(group)
        if (current !== null) {
            clearPortCheck(key)
            setDraftPort(key, null)
            return
        }
        window.clearTimeout(portCheckTimers.current[key])
        const sequence = (portCheckSequences.current[key] ?? 0) + 1
        portCheckSequences.current[key] = sequence
        setDraftPort(key, '')
        setPortCheckStates(previous => ({ ...previous, [key]: { status: 'checking' } }))
        const assignSuggestion = (port: number) => {
            if (portCheckSequences.current[key] !== sequence) return
            const value = String(port)
            setDraftPort(key, value)
            schedulePortCheck(key, value, group.protocol)
        }
        const groupById = new Map(editablePorts.map(item => [portKey(item), item]))
        const groups = editablePorts.map(item => ({
            id: portKey(item),
            service: item.service,
            container_port: item.container_port,
            protocol: item.protocol,
        }))
        void recommendPortForGroup({
            targetId: key,
            groups,
            state: {
                isOpen: id => {
                    const target = groupById.get(id)
                    return target ? displayedPortFromRefs(target) !== null : false
                },
                getPort: id => {
                    const target = groupById.get(id)
                    return target ? displayedPortFromRefs(target) : null
                },
            },
            isCancelled: () => portCheckSequences.current[key] !== sequence,
        }).then(suggested => {
            if (portCheckSequences.current[key] !== sequence) return
            if (suggested === null) {
                setPortCheckStates(previous => ({ ...previous, [key]: { status: 'idle' } }))
                return
            }
            assignSuggestion(suggested)
        }).catch(() => {
            if (portCheckSequences.current[key] !== sequence) return
            setPortCheckStates(previous => ({
                ...previous,
                [key]: { status: 'failed', message: t('appStorePage.install.portCheck.failed') },
            }))
        })
    }
    const resetPortCheckTimers = () => {
        Object.values(portCheckTimers.current).forEach(timer => window.clearTimeout(timer))
        portCheckTimers.current = {}
        portCheckSequences.current = {}
    }
    const cancelPortChanges = () => {
        resetPortCheckTimers()
        setPortDraft({})
        setPortCheckStates({})
        setPortEditing(false)
    }
    const applyPortChanges = async () => {
        if (!canSavePortChanges || isPortSaving) return
        const pendingPortChanges = editablePorts.flatMap((group): PortUpdateItem[] => {
            if (group.container_port === null) return []
            const containerPort = group.container_port
            const protocol: PortUpdateItem['protocol'] = group.protocol === 'udp' ? 'udp' : 'tcp'
            const original = originalPort(group)
            const current = displayedPort(group)
            if (current === null) {
                return original === null ? [] : [{
                    service: group.service,
                    container_port: containerPort,
                    protocol,
                    mapped_port: null,
                }]
            }
            const normalized = String(Number(current))
            if (normalized === original) return []
            return [{
                service: group.service,
                container_port: containerPort,
                protocol,
                mapped_port: Number(normalized),
            }]
        })
        if (!pendingPortChanges.length) {
            resetPortCheckTimers()
            setPortDraft({})
            setPortCheckStates({})
            setPortEditing(false)
            setShowPortSaveConfirm(false)
            setPortSaveError(null)
            return
        }
        setIsPortSaving(true)
        setPortSaveError(null)
        setFeedback(null)
        try {
            const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/ports`, {
                method: 'PUT',
                credentials: 'include',
                headers: {
                    Accept: 'application/json',
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ groups: pendingPortChanges }),
            })
            if (!response.ok) {
                const key = response.status === 409
                    ? 'myAppsDetailPage.accessPanel.portSaveConflict'
                    : response.status === 400
                        ? 'myAppsDetailPage.accessPanel.portSaveInvalid'
                        : 'myAppsDetailPage.accessPanel.portSaveFailed'
                setPortSaveError(t(key))
                return
            }
            setPortApplied(previous => {
                const next = { ...previous }
                pendingPortChanges.forEach(change => {
                    const key = `${change.service}:${change.container_port}/${change.protocol}`
                    next[key] = change.mapped_port === null ? null : String(change.mapped_port)
                })
                return next
            })
            resetPortCheckTimers()
            setPortDraft({})
            setPortCheckStates({})
            setPortEditing(false)
            try {
                await refetch()
                await onUpdated()
            } catch {
                // The port change is already saved; a refresh failure must not turn it into a save error.
            } finally {
                setPortApplied({})
            }
            setShowPortSaveConfirm(false)
            setPortSaveError(null)
            setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.portUpdated') })
        } catch {
            setPortSaveError(t('myAppsDetailPage.accessPanel.portSaveFailed'))
        } finally {
            setIsPortSaving(false)
        }
    }
    useEffect(() => () => {
        Object.values(portCheckTimers.current).forEach(timer => window.clearTimeout(timer))
    }, [])
    useEffect(() => {
        if (!isPortEditing) {
            setPortFloatingBar(null)
            return
        }
        let frame = 0
        const update = () => {
            frame = 0
            const header = portHeaderRef.current
            const table = portTableRef.current
            if (!header || !table) return
            const headerRect = header.getBoundingClientRect()
            const tableRect = table.getBoundingClientRect()
            const left = headerRect.left + headerRect.width / 2
            const barHeight = 42
            const floatingTop = window.innerHeight - barHeight - 48
            const top = Math.min(floatingTop, tableRect.bottom + 8)
            setPortFloatingBar(previous => {
                if (previous
                    && Math.abs(previous.left - left) < 0.5
                    && Math.abs(previous.top - top) < 0.5) return previous
                return { left, top }
            })
        }
        const schedule = () => {
            if (frame) return
            frame = window.requestAnimationFrame(update)
        }
        update()
        window.addEventListener('scroll', schedule, true)
        window.addEventListener('resize', schedule)
        return () => {
            if (frame) window.cancelAnimationFrame(frame)
            window.removeEventListener('scroll', schedule, true)
            window.removeEventListener('resize', schedule)
        }
    }, [isPortEditing])
    const entryGroups = serviceGroups.filter(group => databaseOnly || group.roles.length > 0)
    const renderServiceCell = (service: string, rowCount: number) => (
        <td className="myapps-access-service-cell" rowSpan={rowCount}>
            {service}
            {data?.service_purposes?.[service]?.trim() && <div className="myapps-access-entry-cell">{data.service_purposes[service]}</div>}
        </td>
    )
    const showResultNetwork = entryGroups.some(group => !group.entries.length
        && Boolean(group.internal_address) && !group.external_address)
    const showResultEntry = entryGroups.some(group => group.database_like || group.entries.length > 0
        || group.roles.length > 0 || group.external_address || group.internal_address) ||
        (!databaseOnly && (!showResultNetwork || entryGroups.some(group => !group.internal_address)))
    const canSaveTableBinding = Boolean(currentProfile?.enabled && currentProfile.forward_host && currentProfile.forward_port)
    const hostName = typeof window !== 'undefined' ? window.location.hostname : ''
    const configuredRootDomain = useMemo(() => normalizeConfiguredHost(env?.W9_URL), [env?.W9_URL])
    const supportsRootUrlSelection = useMemo(() => isTruthySetting(env?.W9_URL_REPLACE) && Boolean(env?.W9_URL?.trim()), [env?.W9_URL, env?.W9_URL_REPLACE])

    const currentDomains = useMemo(() => {
        const domains = currentProxyHost?.domain_names ?? []
        return Array.from(new Set(domains.map((item) => item.trim()).filter(isDomainBindingValue)))
    }, [currentProxyHost])

    const accountEntries = useMemo<AccountEntry[]>(() => {
        if (!env) return []
        return Object.entries(env)
            .filter(([key, value]) => key.startsWith('W9_LOGIN') && value?.trim())
            .map(([key, value]) => ({
                key,
                value,
                isPassword: key.toLowerCase().includes('password') || key.toLowerCase().includes('pass'),
            }))
            .sort((left, right) => {
                const rank = (entry: AccountEntry) => {
                    if (entry.key.toLowerCase().includes('user')) return 0
                    if (entry.key.toLowerCase().includes('pass')) return 1
                    return 2
                }
                return rank(left) - rank(right)
            })
    }, [env])

    const profileCandidate = useMemo(
        () => data?.candidates.find((candidate) => getCandidateKey(candidate.forward_host, candidate.forward_port) === getCandidateKey(currentProfile?.forward_host, currentProfile?.forward_port)) ?? null,
        [currentProfile?.forward_host, currentProfile?.forward_port, data?.candidates],
    )
    const resolvedPublicPort = profileCandidate ? getPublishedPort(profileCandidate.published_ports, currentProfile?.forward_port) : ''
    const directPort = env?.W9_HTTP_PORT_SET || env?.W9_HTTPS_PORT_SET || resolvedPublicPort
    const requireHttps = Boolean(currentProfile?.require_https || currentProfile?.default_scheme === 'https' || (!env?.W9_HTTP_PORT && Boolean(env?.W9_HTTPS_PORT)))
    const frontendHref = directPort ? `${currentProfile?.forward_scheme === 'https' ? 'https' : 'http'}://${hostName}:${directPort}` : null
    const backendHref = frontendHref && env?.W9_ADMIN_PATH ? `${frontendHref}${env.W9_ADMIN_PATH}` : null
    const showComposeTargetSelector = isComposeApp
    const showDomainAccessSection = isComposeApp || Boolean(currentProfile?.enabled) || proxyHosts.length > 0 || Boolean(frontendHref || backendHref)
    const currentCertificate = useMemo(
        () => data?.certificates.find((certificate) => certificate.id === currentProxyHost?.certificate_id) ?? null,
        [currentProxyHost?.certificate_id, data?.certificates],
    )
    const currentCertificateLabel = currentProxyHost?.certificate_name || formatCertificateLabel(currentCertificate, i18n.resolvedLanguage ?? 'en', t)
    const containerOptions = useMemo(() => {
        const seen = new Set<string>()
        return (data?.candidates ?? []).filter((candidate) => {
            if (!candidate.container_name || seen.has(candidate.container_name)) return false
            seen.add(candidate.container_name)
            return true
        })
    }, [data?.candidates])
    const selectedContainerCandidates = useMemo(
        () => (data?.candidates ?? []).filter((candidate) => candidate.container_name === selectedContainerName),
        [data?.candidates, selectedContainerName],
    )
    const availableCertificates = useMemo(() => {
        const certificates = [...(data?.certificates ?? [])]
        if (currentProxyHost?.certificate_id && !certificates.some((certificate) => certificate.id === currentProxyHost.certificate_id)) {
            certificates.unshift({
                id: currentProxyHost.certificate_id,
                nice_name: currentCertificateLabel || `#${currentProxyHost.certificate_id}`,
                domain_names: currentDomains,
                provider: 'letsencrypt',
            })
        }
        return certificates
    }, [currentCertificateLabel, currentDomains, currentProxyHost?.certificate_id, data?.certificates])
    const hasStandaloneAdmin = Boolean(env?.W9_ADMIN_PATH?.trim())
    const bindingSummaries = useMemo(() => proxyHosts.map((host) => {
        const hostDomains = host.domain_names.filter(isDomainBindingValue)
        const domain = hostDomains[0] ?? null
        const hostScheme = (host.certificate_id || requireHttps) ? 'https' : (currentProfile?.forward_scheme ?? 'http')
        const baseUrl = domain ? `${hostScheme}://${domain}` : null
        const adminUrl = baseUrl && env?.W9_ADMIN_PATH ? `${baseUrl}${env.W9_ADMIN_PATH}` : null
        const cert = data?.certificates.find((certificate) => certificate.id === host.certificate_id)

        return {
            host,
            cert,
            hostDomains,
            domain,
            hostScheme,
            baseUrl,
            adminUrl,
            certIsLE: cert?.provider === 'letsencrypt',
        }
    }), [currentProfile?.forward_scheme, data?.certificates, env?.W9_ADMIN_PATH, requireHttps, proxyHosts])
    const totalBoundDomains = useMemo(() => bindingSummaries.reduce((count, binding) => count + binding.hostDomains.length, 0), [bindingSummaries])
    const activeRootDomain = useMemo(() => {
        if (configuredRootDomain && bindingSummaries.some((binding) => binding.hostDomains.includes(configuredRootDomain))) {
            return configuredRootDomain
        }
        return bindingSummaries.flatMap((binding) => binding.hostDomains)[0] ?? null
    }, [bindingSummaries, configuredRootDomain])
    const showRootUrlUi = supportsRootUrlSelection && totalBoundDomains > 1
    const domainBindingCards = useMemo(() => bindingSummaries.flatMap((binding) => {
        return {
            key: String(binding.host.proxy_id),
            proxyId: binding.host.proxy_id,
            domains: binding.hostDomains,
            hostScheme: binding.hostScheme,
            rootDomain: showRootUrlUi ? (binding.hostDomains.find((domain) => activeRootDomain === domain) ?? null) : null,
            sslEnabled: Boolean(binding.host.certificate_id),
            sslTone: binding.certIsLE ? 'le' : 'custom',
            sslTooltip: t('myAppsDetailPage.accessPanel.sslEnabled'),
        }
    }), [activeRootDomain, bindingSummaries, showRootUrlUi, t])
    const rootUrlDomainOptions = useMemo(() => bindingSummaries.flatMap((binding) => binding.hostDomains.map((domain) => ({
        key: `${binding.host.proxy_id}-${domain}`,
        domain,
        url: `${binding.hostScheme}://${domain}`,
        isRoot: activeRootDomain === domain,
    }))), [activeRootDomain, bindingSummaries])
    const serviceAccessCards = useMemo(() => {
        if (showAccessTables) return []
        if (bindingSummaries.length > 0) {
            const cards: Array<{
                key: string
                title: string
                subtitle: string
                url: string
                tone: 'app' | 'admin'
            }> = []
            const rootBinding = bindingSummaries.find((item) => activeRootDomain ? item.hostDomains.includes(activeRootDomain) : false) ?? bindingSummaries[0]
            const rootScheme = rootBinding?.host.certificate_id ? 'https' : (currentProfile?.forward_scheme ?? 'http')
            const rootBaseUrl = activeRootDomain ? `${rootScheme}://${activeRootDomain}` : rootBinding?.baseUrl ?? null
            if (rootBaseUrl) {
                cards.push({
                    key: `app-${rootBinding?.host.proxy_id ?? 'root'}`,
                    title: t('myAppsDetailPage.accessPanel.entryCardAppTitle'),
                    subtitle: t('myAppsDetailPage.accessPanel.entryAddressLabel'),
                    url: rootBaseUrl,
                    tone: 'app',
                })
            }

            if (hasStandaloneAdmin && rootBaseUrl && env?.W9_ADMIN_PATH) {
                const adminUrl = `${rootBaseUrl}${env.W9_ADMIN_PATH}`
                if (adminUrl) {
                    cards.push({
                        key: `admin-${rootBinding?.host.proxy_id ?? 'root'}`,
                        title: t('myAppsDetailPage.accessPanel.entryCardAdminTitle'),
                        subtitle: t('myAppsDetailPage.accessPanel.entryAddressLabel'),
                        url: adminUrl,
                        tone: 'admin',
                    })
                }
            }

            return cards
        }

        const cards: Array<{
            key: string
            title: string
            subtitle: string
            url: string
            tone: 'app' | 'admin'
        }> = []
        if (frontendHref) {
            cards.push({
                key: 'direct-app',
                title: t('myAppsDetailPage.accessPanel.entryCardAppTitle'),
                subtitle: t('myAppsDetailPage.accessPanel.entryAddressLabel'),
                url: frontendHref,
                tone: 'app',
            })
        }
        if (hasStandaloneAdmin && backendHref) {
            cards.push({
                key: 'direct-admin',
                title: t('myAppsDetailPage.accessPanel.entryCardAdminTitle'),
                subtitle: t('myAppsDetailPage.accessPanel.entryAddressLabel'),
                url: backendHref,
                tone: 'admin',
            })
        }
        return cards
    }, [activeRootDomain, backendHref, bindingSummaries, currentProfile?.forward_scheme, env?.W9_ADMIN_PATH, frontendHref, hasStandaloneAdmin, showAccessTables, t])
    const nonWebConnections = useMemo<NonWebConnectionEntry[]>(() => {
        if (isComposeApp || serviceAccessCards.length > 0 || !env) return []

        const resolvedHost = configuredRootDomain || currentDomains[0] || hostName || '-'

        return Object.entries(env)
            .filter(([key, value]) => key.endsWith('PORT_SET') && !['W9_HTTP_PORT_SET', 'W9_HTTPS_PORT_SET'].includes(key) && value?.trim())
            .map(([key, value]) => {
                const port = String(value).trim()
                const host = resolvedHost
                return {
                    key,
                    title: getConnectionTitle(t),
                    host,
                    port,
                    address: host && host !== '-' ? `${host}:${port}` : port,
                }
            })
    }, [configuredRootDomain, currentDomains, env, hostName, isComposeApp, serviceAccessCards.length, t])
    // The host port in ``env`` is what an external client connects to; other containers use the
    // container name and its private port. The pairing comes from the container port list, which
    // is the only source that also works for applications that *are* the database and therefore
    // never declare ``database[]``.
    const databaseEndpoint = useMemo(() => {
        if (nonWebConnections.length === 0) return null
        return resolveEndpointFromCandidates(
            data?.candidates,
            nonWebConnections.map((connection) => connection.port),
        )
    }, [data?.candidates, nonWebConnections])
    const databaseEndpointAddress = useMemo(() => formatDatabaseEndpoint(databaseEndpoint), [databaseEndpoint])
    const containerNetwork = (env?.W9_NETWORK ?? '').trim()
    // Until the access payload arrives the container ports are unknown; rendering the legacy rows
    // first would flash a different design before the final layout settles.
    const connectionsReady = !isLoading || Boolean(data)

    async function copyConnectionValue(value: string) {
        try {
            await copyTextWithFallback(value)
            setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.copySuccess') })
        } catch {
            setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.copyFailed') })
        }
    }
    const showRootUrlCard = showRootUrlUi
    const combinedSectionTitle = accountEntries.length > 0
        ? (serviceAccessCards.length > 0
            ? t('myAppsDetailPage.accessPanel.credentialsTitle')
            : t('myAppsDetailPage.accessPanel.credentialsOnlyTitle'))
        : t('myAppsDetailPage.accessPanel.serviceEntryTitle')
    const isEditingBinding = bindDialogProxyId !== null
    const usesChipDomainEditor = isEditingBinding && bindDialogInitialDomainCount > 1
    const bindDialogEditableCount = isEditingBinding ? Math.max(bindDialogInitialDomainCount, 1) : 1
    const canAppendBindDialogDomain = usesChipDomainEditor && bindDialogDomains.length < bindDialogInitialDomainCount
    const canSubmitBindDialog = isEditingBinding
        ? (usesChipDomainEditor ? bindDialogDomains.length > 0 : Boolean(bindDialogDomainInput.trim()))
        : Boolean(bindDialogDomainInput.trim())
    const canSubmitBindDialogWithTarget = canSubmitBindDialog && (bindDialogTarget !== null || !showComposeTargetSelector || Boolean(selectedCandidateKey))
    const defaultCustomCertName = useMemo(() => {
        if (bindDialogProxyId !== null) {
            return bindDialogDomains[0] ?? ''
        }
        return bindDialogDomainInput.trim()
    }, [bindDialogDomainInput, bindDialogDomains, bindDialogProxyId])

    useEffect(() => {
        if (showDeleteConfirm) return
        if (proxyHosts.length === 0) {
            if (selectedProxyId !== null) setSelectedProxyId(null)
            return
        }
        if (selectedProxyId === null || !proxyHosts.some((host) => host.proxy_id === selectedProxyId)) {
            setSelectedProxyId(proxyHosts[0].proxy_id)
        }
    }, [proxyHosts, selectedProxyId, showDeleteConfirm])

    useEffect(() => {
        if (!currentProfile) return
        setSelectedScheme(currentProfile.forward_scheme)
        setSelectedContainerName(currentProfile.forward_host ?? '')
        setSelectedTargetPort(currentProfile.forward_port ? String(currentProfile.forward_port) : '')
        setSelectedCandidateKey(getCandidateKey(currentProfile.forward_host, currentProfile.forward_port))
    }, [currentProfile])

    useEffect(() => {
        if (selectedContainerName || (data?.candidates?.length ?? 0) === 0) return
        const firstCandidate = data?.candidates?.[0]
        if (!firstCandidate) return
        setSelectedContainerName(firstCandidate.container_name)
        setSelectedTargetPort(String(firstCandidate.forward_port))
        setSelectedCandidateKey(getCandidateKey(firstCandidate.forward_host, firstCandidate.forward_port))
    }, [data?.candidates, selectedContainerName])

    useEffect(() => {
        if (!selectedContainerName) {
            setSelectedCandidateKey('')
            return
        }

        const matchingCandidates = (data?.candidates ?? []).filter((candidate) => candidate.container_name === selectedContainerName)
        if (matchingCandidates.length === 0) {
            setSelectedCandidateKey('')
            return
        }

        const matchingPort = selectedTargetPort ? matchingCandidates.find((candidate) => String(candidate.forward_port) === selectedTargetPort) : null
        const resolvedCandidate = matchingPort ?? matchingCandidates[0]
        setSelectedTargetPort(String(resolvedCandidate.forward_port))
        setSelectedCandidateKey(getCandidateKey(resolvedCandidate.forward_host, resolvedCandidate.forward_port))
    }, [data?.candidates, selectedContainerName, selectedTargetPort])
    useEffect(() => {
        if (bindDialogCertAction !== 'upload' || !isCustomCertNameAuto) return
        setCustomCertName(defaultCustomCertName)
    }, [bindDialogCertAction, defaultCustomCertName, isCustomCertNameAuto])

    async function persistProfileSelection() {
        if (!showComposeTargetSelector) return
        if (!selectedCandidateKey) {
            throw new Error(t('myAppsDetailPage.accessPanel.composeDefinitionRequired'))
        }

        const [forwardHost, forwardPort] = selectedCandidateKey.split(':')
        const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/profile`, {
            method: 'PUT',
            credentials: 'include',
            headers: {
                Accept: 'application/json',
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                enabled: true,
                forward_host: forwardHost || null,
                forward_port: Number(forwardPort || 0) || null,
                forward_scheme: selectedScheme,
            }),
        })

        if (!response.ok) {
            throw new Error(await parseJsonError(response, `Failed to save access target: ${response.status}`))
        }
    }

    async function ensureDomainBinding(nextDomains: string[], certificateId: number | null, sslForced: boolean, overrideProxyId?: number | null) {
        const effectiveProxyId = overrideProxyId !== undefined ? overrideProxyId : (currentProxyHost?.proxy_id ?? null)
        const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/domains`, {
            method: 'PUT',
            credentials: 'include',
            headers: {
                Accept: 'application/json',
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                domain_names: nextDomains,
                certificate_id: certificateId,
                ssl_forced: sslForced,
                proxy_id: effectiveProxyId,
                ...(isBindDialogOpen && bindDialogTarget ? { service: bindDialogTarget.service, container_port: bindDialogTarget.container_port } : null),
            }),
        })

        if (!response.ok) {
            throw new Error(await parseJsonError(response, `Failed to save access settings: ${response.status}`))
        }

        return response.json() as Promise<{ proxy_id?: number }>
    }

    function openDeleteDialog(proxyId: number) {
        setDeleteReplacementDomain(null)
        setSelectedProxyId(proxyId)
        setSelectedDomainName(null)
        setDeleteFallback(null)
        setDeleteDialogError(null)
        setShowDeleteConfirm(true)
    }

    async function handleDelete() {
        if (!currentProxyHost || (needsDeleteFallback && !deleteFallback)) return

        const deleteDomain = selectedDomainName?.trim() ?? null
        const remainingDomains = currentProxyHost.domain_names
            .map((item) => item.trim())
            .filter((item) => item && item !== deleteDomain)

        setIsDeleting(true)
        setFeedback(null)
        setDeleteDialogError(null)
        try {
            if (deleteDomain && remainingDomains.length > 0) {
                await ensureDomainBinding(remainingDomains, currentProxyHost.certificate_id ?? null, Boolean(currentProxyHost.ssl_forced && currentProxyHost.certificate_id), currentProxyHost.proxy_id)
            } else {
                const params = new URLSearchParams()
                if (needsDeleteFallback && deleteFallback) params.set('fallback', deleteFallback)
                else if (selectedReplacementDomain) params.set('replacement_domain', selectedReplacementDomain)
                const query = params.size ? `?${params}` : ''
                const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/domains/${currentProxyHost.proxy_id}${query}`, {
                    method: 'DELETE',
                    credentials: 'include',
                    headers: {
                        Accept: 'application/json',
                    },
                })

                if (!response.ok) {
                    throw new Error(await parseJsonError(response, `Failed to delete access settings: ${response.status}`))
                }
            }

            setShowDeleteConfirm(false)
            setSelectedDomainName(null)
            setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.deleteSuccess') })
            await refetch()
            await onUpdated()
        } catch (deleteError) {
            setDeleteDialogError(
                isRequestAbortError(deleteError)
                    ? t('myAppsDetailPage.accessPanel.requestTimeout')
                    : deleteError instanceof Error
                        ? deleteError.message
                        : t('myAppsDetailPage.accessPanel.deleteFailed'),
            )
        } finally {
            setIsDeleting(false)
        }
    }

    async function handleRootUrlSelect(domainName: string) {
        const serviceGroup = rootUrlGroup(domainName)
        if (!domainName || isRootUrlSubmitting || (showAccessTables
            ? !serviceGroup || serviceGroup.primary_domain === domainName
            : !supportsRootUrlSelection || activeRootDomain === domainName)) return

        setSubmittingRootDomain(domainName)
        setIsRootUrlSubmitting(true)
        setRootUrlDialogError(null)
        setFeedback(null)
        try {
            const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/root-url`, {
                method: 'PUT',
                credentials: 'include',
                headers: {
                    Accept: 'application/json',
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    domain_name: domainName, ...(showAccessTables && serviceGroup?.can_set_primary_domain
                        ? { service: serviceGroup.service, container_port: serviceGroup.container_port } : {})
                }),
            })

            if (!response.ok) {
                throw new Error(await parseJsonError(response, `Failed to update root URL: ${response.status}`))
            }

            await refetch()
            await onUpdated()
            setPendingRootDomain(null)
            setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.rootUrlUpdated') })
        } catch (rootUrlError) {
            const message = isRequestAbortError(rootUrlError)
                ? t('myAppsDetailPage.accessPanel.requestTimeout')
                : rootUrlError instanceof Error
                    ? rootUrlError.message
                    : t('myAppsDetailPage.accessPanel.genericError')
            if (pendingRootDomain) setRootUrlDialogError(message)
            else setFeedback({ severity: 'error', message })
        } finally {
            setIsRootUrlSubmitting(false)
            setSubmittingRootDomain(null)
        }
    }

    async function readPemFile(file: File) {
        return new Promise<string>((resolve, reject) => {
            const reader = new FileReader()
            reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
            reader.onerror = () => reject(new Error(t('myAppsDetailPage.accessPanel.fileReadFailed')))
            reader.readAsText(file)
        })
    }

    async function handlePemFilePick(
        event: React.ChangeEvent<HTMLInputElement>,
        setter: (value: string) => void,
    ) {
        const file = event.target.files?.[0]
        if (!file) return
        try {
            const text = await readPemFile(file)
            setter(text.trim())
        } catch (error) {
            setFeedback({
                severity: 'error',
                message: error instanceof Error ? error.message : t('myAppsDetailPage.accessPanel.fileReadFailed'),
            })
        } finally {
            event.target.value = ''
        }
    }

    function validateDomainDraft(rawValue: string) {
        const raw = rawValue.trim()
        if (!raw) return t('myAppsDetailPage.accessPanel.domainInvalidError')
        if (raw.includes('://')) return t('myAppsDetailPage.accessPanel.domainNoSchemeError')
        return isDomainBindingValue(raw) ? null : t('myAppsDetailPage.accessPanel.domainInvalidError')
    }

    function commitPendingBindDialogDomain() {
        const pendingRaw = bindDialogDomainInput.trim()
        if (!pendingRaw) {
            setBindDialogDomainInputError(null)
            return
        }

        const validationMessage = validateDomainDraft(pendingRaw)
        if (validationMessage) {
            setBindDialogDomainInputError(validationMessage)
            return
        }

        if (bindDialogDomains.includes(pendingRaw)) {
            setBindDialogDomainInput('')
            setBindDialogDomainInputError(null)
            return
        }

        if (!canAppendBindDialogDomain) {
            setBindDialogDomainInput('')
            setBindDialogDomainInputError(null)
            return
        }

        setBindDialogDomains((prev) => [...prev, pendingRaw])
        setBindDialogDomainInput('')
        setBindDialogDomainInputError(null)
    }

    function removeBindDialogDomainAt(index: number) {
        setBindDialogDomains((prev) => prev.filter((_, domainIndex) => domainIndex !== index))
        if (bindDialogDomainInputError) setBindDialogDomainInputError(null)
    }

    function openBindDialog(
        proxyId: number | null,
        target: typeof bindDialogTarget = null,
        options: { focusHttps?: boolean } = {},
    ) {
        focusCertAfterOpenRef.current = Boolean(options.focusHttps)
        setBindDialogTarget(target)
        setBindWildcardDomain('')
        setBindRecommendation(null)
        setBindDomainChecks(null)
        setBindCheckRefresh(0)
        if (proxyId !== null) {
            const host = proxyHosts.find(h => h.proxy_id === proxyId)
                ?? serviceGroups.flatMap(group => group.bindings).find(h => h.proxy_id === proxyId)
            if (host) {
                const domains = host.domain_names.filter(isDomainBindingValue)
                setBindDialogDomains(domains)
                setBindDialogInitialDomainCount(domains.length)
                setBindDialogDomainInput(domains.length > 1 ? '' : (domains[0] ?? ''))
                const hasCertificate = Boolean(host.certificate_id)
                setBindDialogForceHttps(requireHttps ? true : Boolean(host.ssl_forced && host.certificate_id))
                setBindDialogCertId(host.certificate_id ?? null)
                setBindDialogSslEnabled(requireHttps ? true : (options.focusHttps ? true : hasCertificate))
                setBindDialogCertAction(hasCertificate ? 'existing' : 'letsencrypt')
            }
            setBindDialogProxyId(proxyId)
        } else {
            setBindDialogDomains([])
            setBindDialogInitialDomainCount(0)
            setBindDialogDomainInput(undefined)
            setBindDialogForceHttps(requireHttps)
            setBindDialogCertId(null)
            setBindDialogProxyId(null)
            setBindDialogSslEnabled(requireHttps)
            setBindDialogCertAction('letsencrypt')
        }
        setCertificateEmail('')
        setCustomCertName('')
        setIsCustomCertNameAuto(true)
        setCustomCertKeyPem('')
        setCustomCertPem('')
        setCustomCertIntermediate('')
        setIsBindDialogOpen(true)
    }

    useEffect(() => {
        if (!isBindDialogOpen || !focusCertAfterOpenRef.current) return
        focusCertAfterOpenRef.current = false
        const timer = window.setTimeout(() => {
            certSectionRef.current?.scrollIntoView({ block: 'nearest' })
        }, 0)
        return () => window.clearTimeout(timer)
    }, [isBindDialogOpen])

    function resetBindDialogState() {
        focusCertAfterOpenRef.current = false
        setIsBindDialogOpen(false)
        setBindDialogProxyId(null)
        setBindDialogTarget(null)
        setBindRecommendation(null)
        setBindWildcardDomain('')
        setBindDomainChecks(null)
        setBindCheckRefresh(0)
        setBindDialogDomains([])
        setBindDialogInitialDomainCount(0)
        setBindDialogDomainInput('')
        setBindDialogCertId(null)
        setBindDialogCertAction('letsencrypt')
        setBindDialogDomainInputError(null)
        setBindDialogSslEnabled(requireHttps)
        setBindDialogForceHttps(requireHttps)
        setCertificateEmail('')
        setCustomCertName('')
        setIsCustomCertNameAuto(true)
        setCustomCertKeyPem('')
        setCustomCertPem('')
        setCustomCertIntermediate('')
    }

    function handleCloseBindDialog() {
        if (isBindDialogSubmitting) return
        resetBindDialogState()
    }

    async function handleBindDialogSubmit() {
        // Block if there's an active validation error in domain input
        if (bindDialogDomainInputError) return

        const rawInput = bindDialogDomainInput.trim()
        let domains: string[] = []

        if (isEditingBinding) {
            if (!usesChipDomainEditor) {
                const validationMessage = validateDomainDraft(rawInput)
                if (validationMessage) {
                    setBindDialogDomainInputError(validationMessage)
                    return
                }
                domains = [rawInput]
            } else {
                const editedDomains = bindDialogDomains
                    .map((domain) => domain.trim())
                    .filter(Boolean)

                const invalidEditedDomain = editedDomains.find((domain) => validateDomainDraft(domain) !== null)
                if (invalidEditedDomain) {
                    setBindDialogDomainInputError(validateDomainDraft(invalidEditedDomain))
                    return
                }

                domains = Array.from(new Set(editedDomains))

                if (rawInput) {
                    const validationMessage = validateDomainDraft(rawInput)
                    if (validationMessage) {
                        setBindDialogDomainInputError(validationMessage)
                        return
                    }
                    if (!domains.includes(rawInput)) {
                        if (!canAppendBindDialogDomain) {
                            setBindDialogDomainInput('')
                            setBindDialogDomainInputError(null)
                            return
                        }
                        domains.push(rawInput)
                    }
                }

                if (domains.length > bindDialogEditableCount) {
                    setBindDialogDomainInputError(t('myAppsDetailPage.accessPanel.domainEditLimitError'))
                    return
                }
            }
        } else {
            const validationMessage = validateDomainDraft(rawInput)
            if (validationMessage) {
                setBindDialogDomainInputError(validationMessage)
                return
            }
            domains = [rawInput]
        }

        if (domains.length === 0) {
            setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.validation') })
            return
        }

        // Validate cert-action-specific fields
        if (bindDialogSslEnabled && bindDialogCertAction === 'letsencrypt' && !certificateEmail.trim()) {
            setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.emailValidation') })
            return
        }
        if (bindDialogSslEnabled && bindDialogCertAction === 'existing' && bindDialogCertId === null) {
            setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.existingCertRequired') })
            return
        }
        if (bindDialogSslEnabled && bindDialogCertAction === 'upload' && (!customCertPem.trim() || !customCertKeyPem.trim())) {
            setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.customCertValidation') })
            return
        }

        if (!isEditingBinding && rawInput) setBindDialogDomainInput(rawInput)
        setIsBindDialogSubmitting(true)
        setFeedback(null)
        try {
            const checked = await checkDomains(domains, window.location.hostname, { fresh: true, excludeProxyId: bindDialogProxyId })
                .catch((): DomainCheckResult => ({}))
            const conflict = domains.find(domain => occupiedBindDomains.has(domain.toLowerCase())
                || checked[domain.toLowerCase()]?.status === 'conflict')
            if (conflict) {
                setBindDialogDomainInputError(`${conflict}: ${t('appStorePage.install.domainCheck.conflict')}`)
                return
            }
            if (!bindDialogTarget) await persistProfileSelection()

            if (bindDialogSslEnabled && bindDialogCertAction === 'letsencrypt') {
                const binding = await ensureDomainBinding(domains, null, false, bindDialogProxyId)
                const effectiveProxyId = (binding.proxy_id ?? (binding as { id?: number }).id ?? bindDialogProxyId) as number | null
                const certResp = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/certificates/letsencrypt`, {
                    method: 'POST',
                    credentials: 'include',
                    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email: certificateEmail.trim(), domain_names: domains, proxy_id: effectiveProxyId }),
                })
                if (!certResp.ok) throw new Error(await parseJsonError(certResp, 'Failed to request certificate'))
                const cert = await certResp.json() as { id?: number; fallback?: boolean }
                if (cert.id) {
                    await ensureDomainBinding(domains, cert.id, requireHttps ? true : bindDialogForceHttps, effectiveProxyId)
                }
                resetBindDialogState()
                await refetch()
                await onUpdated()
                setFeedback({
                    severity: cert.fallback ? 'warning' : 'success',
                    message: t(cert.fallback ? 'myAppsDetailPage.accessPanel.certificateFallbackIssued' : 'myAppsDetailPage.accessPanel.certificateIssued'),
                })
            } else if (bindDialogSslEnabled && bindDialogCertAction === 'upload') {
                const binding = await ensureDomainBinding(domains, null, false, bindDialogProxyId)
                const effectiveProxyId = (binding.proxy_id ?? (binding as { id?: number }).id ?? bindDialogProxyId) as number | null
                const certResp = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/certificates/custom`, {
                    method: 'POST',
                    credentials: 'include',
                    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        nice_name: customCertName.trim() || domains[0],
                        certificate_pem: customCertIntermediate.trim()
                            ? `${customCertPem.trim()}
${customCertIntermediate.trim()}`
                            : customCertPem.trim(),
                        key_pem: customCertKeyPem.trim(),
                        proxy_id: effectiveProxyId,
                        domain_names: domains,
                    }),
                })
                if (!certResp.ok) throw new Error(await parseJsonError(certResp, 'Failed to upload certificate'))
                const cert = await certResp.json() as { id?: number }
                if (cert.id) {
                    await ensureDomainBinding(domains, cert.id, requireHttps ? true : bindDialogForceHttps, effectiveProxyId)
                }
                resetBindDialogState()
                await refetch()
                await onUpdated()
                setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.customCertUploaded') })
            } else {
                const certificateId = bindDialogSslEnabled ? bindDialogCertId : null
                const sslForced = requireHttps ? true : (bindDialogSslEnabled && bindDialogCertId !== null && bindDialogForceHttps)
                await ensureDomainBinding(domains, certificateId, sslForced, bindDialogProxyId)
                resetBindDialogState()
                await refetch()
                await onUpdated()
                setFeedback({ severity: 'success', message: t(bindDialogProxyId !== null ? 'myAppsDetailPage.accessPanel.updateSuccess' : 'myAppsDetailPage.accessPanel.createSuccess') })
            }
        } catch (err) {
            setFeedback({
                severity: 'error',
                message: isRequestAbortError(err)
                    ? t('myAppsDetailPage.accessPanel.requestTimeout')
                    : err instanceof Error ? err.message : t('myAppsDetailPage.accessPanel.genericError'),
            })
        } finally {
            setIsBindDialogSubmitting(false)
        }
    }

    return (
        <div className="myapps-access-panel">
            {isLoading ? (
                <div className="myapps-access-loading-overlay">
                    <CircularProgress size={18} />
                    <span>{t('myAppsDetailPage.accessPanel.loading')}</span>
                </div>
            ) : null}

            {error && !(isConnectionUnavailable && isPlatformUnavailableError(error)) ? (
                <Alert
                    action={
                        <Button color="inherit" onClick={() => void refetch()} size="small">
                            {t('myAppsDetailPage.states.retry')}
                        </Button>
                    }
                    severity="warning"
                    variant="outlined"
                >
                    {t('myAppsDetailPage.accessPanel.loadError', { statusCode: error.statusCode ?? 'unknown' })}
                </Alert>
            ) : null}

            {showAccessTables && data ? (
                <div className="myapps-access-tables">
                    <section className="myapps-access-section">
                        <div className="myapps-access-section-head">
                            <div className="myapps-section-label-bar">
                                <span className="myapps-section-label-indicator" />
                                <span className="myapps-section-label-text">{t('myAppsDetailPage.accessPanel.resultTitle')}</span>
                            </div>
                        </div>
                        <div className="myapps-access-inner-card">
                            <table className="myapps-access-table is-result">
                                <thead><tr>
                                    <th className="myapps-access-col-service" scope="col">{t('myAppsDetailPage.accessPanel.colService')}</th>
                                    {showResultEntry && <th className="myapps-access-col-entry" scope="col">{t('myAppsDetailPage.accessPanel.colEntry')}</th>}
                                    <th scope="col">{t('myAppsDetailPage.accessPanel.colAccessUrl')}</th>
                                    {canOpenCredentials && <th className="myapps-access-col-credentials" scope="col">{t('myAppsDetailPage.accessPanel.credentialsColumn')}</th>}
                                    <th className="myapps-access-col-more" scope="col">{t('myAppsDetailPage.accessPanel.colActions')}</th>
                                </tr></thead>
                                <tbody>
                                    {serviceGroupRows.flatMap(groups => {
                                        const rows = groups.filter(group => entryGroups.includes(group)).flatMap<AccessResultRow>(group => {
                                            if (group.entries.length) {
                                                return group.entries.map(entry => ({
                                                    key: entry.role, group, entry, entryLabel: entry.role,
                                                    address: entry.url, network: 'external', internalAddress: null, scheme: null, sshCommand: null,
                                                }))
                                            }
                                            const externalAddress = group.external_address ?? null
                                            const internalAddress = group.internal_address ?? null
                                            const scheme = group.schemes?.length === 1 ? group.schemes[0] : null
                                            if (externalAddress || internalAddress) {
                                                const primaryAddress = externalAddress ?? internalAddress
                                                return [{
                                                    key: group.roles.join('-') || 'service', group, entry: null,
                                                    entryLabel: group.roles.length ? group.roles.join(' / ') : (group.usage ?? null),
                                                    address: primaryAddress,
                                                    network: externalAddress ? 'external' : 'internal',
                                                    internalAddress: externalAddress ? internalAddress : null,
                                                    scheme,
                                                    sshCommand: scheme?.toLowerCase() === 'ssh' && primaryAddress
                                                        ? buildSshCommand(primaryAddress, appName) : null,
                                                }]
                                            }
                                            return [{
                                                key: 'empty', group, entry: null, entryLabel: null,
                                                address: null, network: null, internalAddress: null, scheme: null, sshCommand: null,
                                            }]
                                        })
                                        return rows.map(({ group, entry, key, entryLabel, address, network, internalAddress, scheme, sshCommand }, index) => {
                                            const formattedAddress = address ? formatConnectionAddress(scheme, address) : null
                                            const formattedInternalAddress = internalAddress ? formatConnectionAddress(scheme, internalAddress) : null
                                            const primaryAddress = entry?.url ?? formattedAddress ?? ''
                                            const schemeLabel = protocolLabel(scheme)
                                            const showScheme = Boolean(schemeLabel && !connectionUriScheme(scheme)
                                                && schemeLabel.toLowerCase() !== (entryLabel ?? '').toLowerCase())
                                            const credentialRoles = entry ? [entry.role] : group.roles
                                            const showCredentials = credentialRoles.length
                                                ? credentialRoles.some(role => hasRoleCredentials(role))
                                                : hasRoleCredentials('')
                                            const networkLabel = network === 'internal'
                                                ? t('myAppsDetailPage.accessPanel.networkInternal')
                                                : network === 'external'
                                                    ? t('myAppsDetailPage.accessPanel.networkExternal')
                                                    : null
                                            const networkHint = network === 'internal'
                                                ? t('myAppsDetailPage.accessPanel.networkInternalHint')
                                                : network === 'external'
                                                    ? t('myAppsDetailPage.accessPanel.networkExternalHint')
                                                    : undefined
                                            const networkIcon = network === 'internal'
                                                ? <Network size={15} />
                                                : network === 'external'
                                                    ? <Globe size={15} />
                                                    : null
                                            return (
                                                <tr key={`${portKey(group)}-${key}-${index}`}>
                                                    {index === 0 && renderServiceCell(group.service, rows.length)}
                                                    {showResultEntry && <td className="myapps-access-entry-cell">
                                                        {entry ? entry.role : entryLabel ?? group.roles.map(role => <div key={role}>{role}</div>)}
                                                    </td>}
                                                    {entry ? (
                                                        <td>
                                                            <div className="myapps-access-address-line">
                                                                {networkIcon && <Tooltip slotProps={squareTooltipSlotProps} title={networkHint}><span aria-label={networkLabel ?? undefined} className="myapps-access-network-icon">{networkIcon}</span></Tooltip>}
                                                                <a className="myapps-access-address-link" href={entry.url} rel="noreferrer" target="_blank">{entry.url}</a>
                                                            </div>
                                                        </td>
                                                    ) : formattedAddress ? (
                                                        <td>
                                                            <div className="myapps-access-address-line">
                                                                {networkIcon && <Tooltip slotProps={squareTooltipSlotProps} title={networkHint}><span aria-label={networkLabel ?? undefined} className="myapps-access-network-icon">{networkIcon}</span></Tooltip>}
                                                                {showScheme && <span className="myapps-access-proto">{schemeLabel}</span>}
                                                                <code>{formattedAddress}</code>
                                                            </div>
                                                        </td>
                                                    ) : (
                                                        <td>{t(databaseOnly ? 'myAppsDetailPage.accessPanel.addressEmpty' : 'myAppsDetailPage.accessPanel.browserAccessUnconfigured')}</td>
                                                    )}
                                                    {canOpenCredentials && <td>{showCredentials ? renderCredentialsTrigger(credentialRoles) : null}</td>}
                                                    <td className="myapps-access-more-cell">
                                                        {primaryAddress && (
                                                            <IconButton size="small" aria-haspopup="menu"
                                                                aria-expanded={entryMenu?.address === primaryAddress}
                                                                aria-label={t('myAppsDetailPage.accessPanel.entryMore')}
                                                                title={t('myAppsDetailPage.accessPanel.entryMore')}
                                                                onClick={event => setEntryMenu({
                                                                    anchor: event.currentTarget, address: primaryAddress, url: entry?.url,
                                                                    directUrl: entry?.direct_url, internalAddress: formattedInternalAddress, sshCommand,
                                                                })}>
                                                                <EllipsisVertical size={17} />
                                                            </IconButton>
                                                        )}
                                                    </td>
                                                </tr>
                                            )
                                        })
                                    })}
                                    {!entryGroups.length && (
                                        <tr><td colSpan={2 + Number(showResultEntry)}>{t('myAppsDetailPage.accessPanel.addressEmpty')}</td>
                                            {canOpenCredentials && <td>{renderCredentialsTrigger()}</td>}
                                            <td />
                                        </tr>
                                    )}
                                </tbody>
                            </table>
                            <Menu anchorEl={entryMenu?.anchor} open={entryMenu !== null} onClose={() => setEntryMenu(null)}
                                className="myapps-access-entry-menu" sx={{ zIndex: 1510 }} slotProps={{ paper: { square: true } }}>
                                {entryMenu?.url && <MenuItem component="a" href={entryMenu.url} target="_blank" rel="noreferrer"
                                    onClick={() => setEntryMenu(null)}>{t('myAppsDetailPage.accessPanel.entryOpen')}</MenuItem>}
                                {entryMenu?.directUrl && <MenuItem component="a" href={entryMenu.directUrl} target="_blank" rel="noreferrer"
                                    onClick={() => setEntryMenu(null)}>{t('myAppsDetailPage.accessPanel.entryOpenIp')}</MenuItem>}
                                <MenuItem onClick={() => {
                                    if (entryMenu) void copyConnectionValue(entryMenu.address).finally(() => setEntryMenu(null))
                                }}>{t('myAppsDetailPage.accessPanel.entryCopy')}</MenuItem>
                                {entryMenu?.internalAddress && entryMenu.internalAddress !== entryMenu.address && (
                                    <MenuItem onClick={() => {
                                        if (entryMenu?.internalAddress) {
                                            void copyConnectionValue(entryMenu.internalAddress).finally(() => setEntryMenu(null))
                                        }
                                    }}>{t('myAppsDetailPage.accessPanel.entryCopyInternal')}</MenuItem>
                                )}
                                {entryMenu?.sshCommand && (
                                    <MenuItem onClick={() => {
                                        if (entryMenu?.sshCommand) {
                                            void copyConnectionValue(entryMenu.sshCommand).finally(() => setEntryMenu(null))
                                        }
                                    }}>{t('myAppsDetailPage.accessPanel.entryCopySshCommand')}</MenuItem>
                                )}
                            </Menu>
                        </div>
                    </section>
                    <section className="myapps-access-section">
                        <div className="myapps-access-section-head">
                            <div className="myapps-section-label-bar">
                                <span className="myapps-section-label-indicator" />
                                <span className="myapps-section-label-text">{t('myAppsDetailPage.accessPanel.networkTitle')}</span>
                            </div>
                        </div>
                        <div className={`myapps-access-inner-card${isPortEditing ? ' is-port-editing' : ''}`}>
                            <table className={`myapps-access-table is-network${isPortEditing ? ' has-port-changes' : ''}`} ref={portTableRef}>
                                <thead><tr>
                                    <th className="myapps-access-col-service" scope="col">{t('myAppsDetailPage.accessPanel.colService')}</th>
                                    <th className="myapps-access-col-port" ref={portHeaderRef} scope="col">
                                        <div className="myapps-access-port-header">
                                            <span>{t('myAppsDetailPage.accessPanel.colPortExpose')}</span>
                                            {!isPortEditing && (
                                                <button className="myapps-access-port-header-edit" type="button" disabled={isPortSaving} onClick={() => setPortEditing(true)}
                                                    title={t('myAppsDetailPage.accessPanel.editHostPort')} aria-label={t('myAppsDetailPage.accessPanel.editHostPort')}>
                                                    <Pencil size={14} />
                                                </button>
                                            )}
                                        </div>
                                    </th>
                                    <th className="myapps-access-col-domain" scope="col">{t('myAppsDetailPage.accessPanel.colBoundDomains')}</th>
                                </tr></thead>
                                <tbody>
                                    {serviceGroupRows.flatMap(rows => rows.filter(group => group.container_port !== null).map((group, rowIndex, rows) => ({
                                        group, rowIndex, rowCount: rows.length,
                                    }))).map(({ group, rowIndex, rowCount }) => {
                                        const usage = group.usage?.trim() || group.roles.join(' · ')
                                        const showPrimaryDomain = group.bindings.reduce((count, binding) => count + binding.domain_names.length, 0) > 1
                                            && group.can_set_primary_domain
                                        const primaryDomain = group.primary_domain ?? ''
                                        const bindingPriority = (binding: typeof group.bindings[number]) =>
                                            binding.domain_names.includes(primaryDomain) ? 0 : binding.certificate_id ? 1 : 2
                                        const sortedBindings = [...group.bindings].sort((left, right) => bindingPriority(left) - bindingPriority(right))
                                        const domainTarget = group.domain_scheme && group.container_port !== null
                                            ? { service: group.service, container_port: group.container_port, updatesEnvironment: group.domain_updates_environment } : null
                                        const canBind = domainTarget !== null || (canSaveTableBinding && group.protocol === 'tcp' && group.roles.length > 0 &&
                                            group.forward_host === currentProfile?.forward_host && group.container_port === currentProfile?.forward_port)
                                        const key = portKey(group)
                                        const draftPort = displayedPort(group)
                                        const isPortOpen = draftPort !== null
                                        const portLabel = t('myAppsDetailPage.accessPanel.hostPort')
                                        const openLabel = t('myAppsDetailPage.accessPanel.openHostPort')
                                        const closeLabel = t('myAppsDetailPage.accessPanel.closeHostPort')
                                        const portCheck = portCheckStates[key]
                                        const portCheckStatus = portCheck?.status ?? 'idle'
                                        const portError = portCheckStatus === 'checking' ? '' : (portValidationErrors[key] ?? '')
                                        const portStatusTitle = portCheck?.message
                                            ?? (portCheckStatus === 'checking' ? t('appStorePage.install.portCheck.checking')
                                                : portCheckStatus === 'available' ? t('appStorePage.install.portCheck.available')
                                                    : '')
                                        return (
                                            <tr className={rowIndex === 0 ? 'is-service-group-start' : undefined} key={`${group.service}-${group.container_port}-${group.protocol}`}>
                                                {rowIndex === 0 && renderServiceCell(group.service, rowCount)}
                                                <td className="myapps-access-port-cell">{group.container_port === null ? '—' : <>
                                                    <div className="myapps-access-port-control is-editable">
                                                        <div className="myapps-access-port-service">
                                                            <span className="myapps-access-port-service-name">{group.container_port}/{group.protocol.toUpperCase()}</span>
                                                            {usage && <span className="myapps-access-port-service-usage">{usage}</span>}
                                                        </div>
                                                        <span aria-hidden="true">{'\u2192'}</span>
                                                        <div className={`myapps-access-port-entry${isPortOpen ? '' : ' is-closed'}${portError ? ' is-error' : ''}`}>
                                                            <input
                                                                aria-label={`${portLabel}: ${key}`}
                                                                disabled={isPortSaving}
                                                                inputMode="numeric"
                                                                maxLength={5}
                                                                placeholder={isPortOpen ? t('appStorePage.install.portCheck.required') : t('myAppsDetailPage.accessPanel.portClosed')}
                                                                readOnly={!isPortOpen}
                                                                value={draftPort ?? ''}
                                                                onChange={event => changePort(group, event.target.value)}
                                                                onKeyDown={event => {
                                                                    if (event.key !== 'Enter') return
                                                                    event.preventDefault()
                                                                    event.stopPropagation()
                                                                    const value = (draftPort ?? '').trim()
                                                                    if (isValidPort(value)) {
                                                                        setPortDraft(previous => ({ ...previous, [key]: String(Number(value)) }))
                                                                        event.currentTarget.blur()
                                                                    }
                                                                }} />
                                                            {isPortOpen && portCheckStatus !== 'idle' && (
                                                                <span
                                                                    className={`myapps-access-port-status is-${portCheckStatus}`}
                                                                    role="status"
                                                                    title={portStatusTitle}
                                                                    onClick={() => {
                                                                        const value = (draftPort ?? '').trim()
                                                                        if (isValidPort(value)) schedulePortCheck(key, value, group.protocol)
                                                                    }}>
                                                                    {portCheckStatus === 'checking'
                                                                        ? <CircularProgress size={12} />
                                                                        : portCheckStatus === 'available'
                                                                            ? <Check size={14} />
                                                                            : <X size={14} />}
                                                                </span>
                                                            )}
                                                            <button
                                                                aria-label={`${isPortOpen ? closeLabel : openLabel}: ${key}`}
                                                                aria-pressed={isPortOpen}
                                                                className={`myapps-access-port-toggle${isPortOpen ? ' is-on' : ''}`}
                                                                disabled={isPortSaving}
                                                                onClick={() => togglePort(group)}
                                                                title={isPortOpen ? closeLabel : openLabel}
                                                                type="button">
                                                                {isPortOpen ? <Plug size={13} /> : <Unplug size={13} />}
                                                            </button>
                                                        </div>
                                                    </div>
                                                    {portError && <div className="myapps-access-port-error" role="alert">{portError}</div>}
                                                </>}</td>
                                                <td className="myapps-access-domain-column">
                                                    {(() => {
                                                        if (!sortedBindings.length) {
                                                            return canBind
                                                                ? <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.addDomain')}><span className="myapps-domain-action-tooltip"><button className="myapps-access-domain-add is-empty" disabled={isPortEditing} onClick={() => openBindDialog(null, domainTarget)} type="button" aria-label={t('myAppsDetailPage.accessPanel.addDomain')}><IconPlus /><span>{t('myAppsDetailPage.accessPanel.addDomain')}</span></button></span></Tooltip>
                                                                : <span className="myapps-access-domain-unsupported">{t('myAppsDetailPage.accessPanel.domainUnsupported')}</span>
                                                        }
                                                        const items: ReactNode[] = []
                                                        let rowNumber = 0
                                                        sortedBindings.forEach((binding, bindingIndex) => {
                                                            if (bindingIndex > 0) {
                                                                rowNumber += 1
                                                                items.push(<div className="myapps-access-domain-separator" key={`separator-${binding.proxy_id}`} style={{ gridColumn: '1 / -1', gridRow: rowNumber }} />)
                                                            }
                                                            const domains = [...binding.domain_names].sort((left, right) =>
                                                                Number(right === primaryDomain) - Number(left === primaryDomain)
                                                            )
                                                            const displayDomains: Array<string | null> = domains.length ? domains : [null]
                                                            const firstRow = rowNumber + 1
                                                            const rowSpan = displayDomains.length
                                                            displayDomains.forEach((domain, domainIndex) => {
                                                                rowNumber += 1
                                                                const currentRow = rowNumber
                                                                const url = domain ? `${binding.certificate_id ? 'https' : 'http'}://${domain}` : ''
                                                                items.push(
                                                                    <Fragment key={`${binding.proxy_id}-${domain ?? 'empty'}`}>
                                                                        {domainIndex === 0 && (
                                                                            <span className="myapps-domain-https-cell" style={{ gridColumn: 1, gridRow: `${firstRow} / span ${rowSpan}` }}>
                                                                                <Tooltip slotProps={squareTooltipSlotProps} title={binding.certificate_id ? t('myAppsDetailPage.accessPanel.manageHttps') : t('myAppsDetailPage.accessPanel.enableHttps')}>
                                                                                    <span className="myapps-domain-action-tooltip">
                                                                                        <button
                                                                                            aria-label={binding.certificate_id ? t('myAppsDetailPage.accessPanel.manageHttps') : t('myAppsDetailPage.accessPanel.enableHttps')}
                                                                                            className={`myapps-domain-ssl-button${binding.certificate_id ? ' is-secure' : ''}`}
                                                                                            disabled={isPortEditing || !canBind}
                                                                                            onClick={() => openBindDialog(binding.proxy_id, domainTarget, { focusHttps: true })}
                                                                                            type="button">
                                                                                            {binding.certificate_id ? <ShieldCheck size={16} /> : <ShieldOff size={16} />}
                                                                                        </button>
                                                                                    </span>
                                                                                </Tooltip>
                                                                            </span>
                                                                        )}
                                                                        {domain && (
                                                                            <a className={`myapps-access-address-link${isPortEditing ? ' is-disabled' : ''}`} href={url} rel="noreferrer" target="_blank" style={{ gridColumn: 2, gridRow: currentRow }} title={url} onClick={event => { if (isPortEditing) event.preventDefault() }}>{domain}</a>
                                                                        )}
                                                                        {showPrimaryDomain && domain && (domain === primaryDomain ? (
                                                                            <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.rootUrlBadge')}>
                                                                                <span className="myapps-access-chip-star is-on" style={{ gridColumn: 3, gridRow: currentRow }} aria-label={t('myAppsDetailPage.accessPanel.rootUrlBadge')}><House size={14} strokeWidth={2.8} /></span>
                                                                            </Tooltip>
                                                                        ) : binding.enabled !== false ? (
                                                                            <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.setAsRootUrl')}>
                                                                                <span className="myapps-domain-action-tooltip" style={{ gridColumn: 3, gridRow: currentRow }}>
                                                                                    <button className="myapps-access-chip-star" type="button" disabled={isRootUrlSubmitting || isPortEditing} aria-label={`${t('myAppsDetailPage.accessPanel.setAsRootUrl')}: ${domain}`} onClick={() => setPendingRootDomain(domain)}><House size={14} /></button>
                                                                                </span>
                                                                            </Tooltip>
                                                                        ) : null)}
                                                                        {domainIndex === 0 && (
                                                                            <div className="myapps-access-domain-cell-actions" style={{ gridColumn: showPrimaryDomain ? 4 : 3, gridRow: `${firstRow} / span ${rowSpan}` }}>
                                                                                {canBind && bindingIndex === sortedBindings.length - 1 && (
                                                                                    <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.addDomain')}>
                                                                                        <span className="myapps-domain-action-tooltip">
                                                                                            <button className="myapps-access-domain-add" disabled={isPortEditing} onClick={() => openBindDialog(null, domainTarget)} type="button" aria-label={t('myAppsDetailPage.accessPanel.addDomain')}>
                                                                                                <IconPlus />
                                                                                            </button>
                                                                                        </span>
                                                                                    </Tooltip>
                                                                                )}
                                                                                {canBind && (
                                                                                    <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.editDomain')}>
                                                                                        <span className="myapps-domain-action-tooltip">
                                                                                            <IconButton disabled={isPortEditing} onClick={() => openBindDialog(binding.proxy_id, domainTarget)} size="small" aria-label={t('myAppsDetailPage.accessPanel.editDomain')}><IconEdit /></IconButton>
                                                                                        </span>
                                                                                    </Tooltip>
                                                                                )}
                                                                                {canBind && (
                                                                                    <Tooltip slotProps={squareTooltipSlotProps} title={t('myAppsDetailPage.accessPanel.deleteDomain')}>
                                                                                        <span className="myapps-domain-action-tooltip">
                                                                                            <IconButton className="is-danger" disabled={isPortEditing} onClick={() => openDeleteDialog(binding.proxy_id)} size="small" aria-label={t('myAppsDetailPage.accessPanel.deleteDomain')}><IconDelete /></IconButton>
                                                                                        </span>
                                                                                    </Tooltip>
                                                                                )}
                                                                            </div>
                                                                        )}
                                                                    </Fragment>
                                                                )
                                                            })
                                                        })
                                                        return (
                                                            <div className={`myapps-access-domain-list${showPrimaryDomain ? ' has-root-actions' : ''}`}>
                                                                {items}
                                                            </div>
                                                        )
                                                    })()}
                                                </td>
                                            </tr>
                                        )
                                    })}
                                    {editablePorts.length === 0 && <tr><td colSpan={3}>{t('myAppsDetailPage.accessPanel.noManagedPorts')}</td></tr>}
                                </tbody>
                            </table>
                            {isPortEditing && portFloatingBar && (
                                <div className="myapps-access-port-floating" style={{ left: portFloatingBar.left, top: portFloatingBar.top }}>
                                    <button className="myapps-access-port-header-action" type="button" disabled={isPortSaving} onClick={cancelPortChanges}>{t('myAppsDetailPage.accessPanel.cancelPort')}</button>
                                    <button className="myapps-access-port-header-action is-primary" type="button" disabled={!canSavePortChanges || isPortSaving} onClick={() => { setPortSaveError(null); setPortConfirmSummary(portConfirmSummaries); setShowPortSaveConfirm(true) }}>{isPortSaving ? t('myAppsDetailPage.accessPanel.processing') : t('myAppsDetailPage.accessPanel.savePort')}</button>
                                </div>
                            )}
                        </div>
                    </section>
                </div>
            ) : null}

            {!showAccessTables && showDomainAccessSection ? (
                <div className="myapps-access-section myapps-access-binding-section">
                    <div className="myapps-access-section-head">
                        <div className="myapps-section-label-stack">
                            <div className="myapps-section-label-bar">
                                <span className="myapps-section-label-indicator" />
                                <span className="myapps-section-label-text">{t('myAppsDetailPage.accessPanel.customBindingTitle')}</span>
                            </div>
                        </div>
                        <button className="myapps-bind-domain-btn" onClick={() => openBindDialog(null)} type="button">
                            <IconPlus />
                            {t('myAppsDetailPage.accessPanel.bindDomain')}
                        </button>
                    </div>

                    {domainBindingCards.length > 0 ? (
                        <div className="myapps-binding-card-list">
                            {domainBindingCards.map((binding) => (
                                <div className="myapps-binding-card" key={binding.key}>
                                    <div className="myapps-binding-card-main">
                                        <div className="myapps-binding-card-copy">
                                            <div className="myapps-binding-card-domain-row">
                                                {binding.domains.map((domain) => (
                                                    <a
                                                        href={`${binding.hostScheme}://${domain}`}
                                                        key={domain}
                                                        target="_blank"
                                                        rel="noreferrer"
                                                        className="myapps-route-domain-chip"
                                                    >
                                                        {domain}
                                                    </a>
                                                ))}
                                            </div>
                                        </div>
                                    </div>
                                    <div className="myapps-binding-card-side">
                                        {binding.sslEnabled ? (
                                            <span className={`myapps-cert-type-chip is-${binding.sslTone} is-ssl-only`} title={binding.sslTooltip} aria-label={binding.sslTooltip}>
                                                <IconSslShield />
                                            </span>
                                        ) : null}
                                        <div className="myapps-binding-card-actions">
                                            <IconButton onClick={() => openBindDialog(binding.proxyId)} size="small" title={t('myAppsDetailPage.accessPanel.edit')}>
                                                <IconEdit />
                                            </IconButton>
                                            <IconButton onClick={() => openDeleteDialog(binding.proxyId)} size="small" title={t('myAppsDetailPage.accessPanel.deleteDomain')}>
                                                <IconDelete />
                                            </IconButton>
                                        </div>
                                    </div>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <div className="myapps-access-binding-empty">
                            <div className="myapps-access-binding-empty-icon">
                                <IconEntryEmpty />
                            </div>
                            <div className="myapps-access-binding-empty-title">{t('myAppsDetailPage.accessPanel.bindingEmptyTitle')}</div>
                        </div>
                    )}
                </div>
            ) : null}

            {showRootUrlCard ? (
                <div className="myapps-access-section myapps-root-url-section">
                    <div className="myapps-access-section-head">
                        <div className="myapps-section-label-stack">
                            <div className="myapps-section-label-bar">
                                <span className="myapps-section-label-indicator" />
                                <span className="myapps-section-label-text">{t('myAppsDetailPage.accessPanel.rootUrlCardTitle')}</span>
                            </div>
                            <p className="myapps-section-label-desc">{t('myAppsDetailPage.accessPanel.rootUrlCardDescription')}</p>
                        </div>
                    </div>
                    <div className={`myapps-root-url-list ${rootUrlDomainOptions.length === 1 ? 'is-single' : ''}`}>
                        {rootUrlDomainOptions.map((option) => {
                            const isThisSubmitting = isRootUrlSubmitting && option.domain === submittingRootDomain
                            return (
                                <div
                                    className={`myapps-root-url-option ${option.isRoot ? 'is-active' : ''} ${isThisSubmitting ? 'is-submitting' : ''}`}
                                    key={option.key}
                                >
                                    <span className={`myapps-root-url-indicator ${option.isRoot ? 'is-active' : ''}`} aria-hidden="true">
                                        <span className="myapps-route-root-dot" />
                                    </span>
                                    <span className="myapps-root-url-copy">
                                        <span className="myapps-root-url-domain">{option.domain}</span>
                                        <span className="myapps-root-url-link">{option.url}</span>
                                    </span>
                                    {option.isRoot ? (
                                        <span className="myapps-root-url-status is-active">
                                            {t('myAppsDetailPage.accessPanel.rootUrlBadge')}
                                        </span>
                                    ) : (
                                        <button
                                            className="myapps-root-url-action-btn"
                                            disabled={isRootUrlSubmitting || isPortEditing}
                                            onClick={() => setPendingRootDomain(option.domain)}
                                            title={t('myAppsDetailPage.accessPanel.setAsRootUrl')}
                                            type="button"
                                        >
                                            {isThisSubmitting ? (
                                                <>
                                                    <CircularProgress size={12} sx={{ color: 'inherit' }} />
                                                    <span>{t('myAppsDetailPage.accessPanel.processing')}</span>
                                                </>
                                            ) : (
                                                t('myAppsDetailPage.accessPanel.setAsRootUrl')
                                            )}
                                        </button>
                                    )}
                                </div>
                            )
                        })}
                    </div>
                </div>
            ) : null}

            {nonWebConnections.length > 0 && connectionsReady ? (
                <div className="myapps-access-section myapps-service-connection-section">
                    <div className="myapps-access-section-head">
                        <div className="myapps-section-label-stack">
                            <div className="myapps-section-label-bar">
                                <span className="myapps-section-label-indicator" />
                                <span className="myapps-section-label-text">{t('myAppsDetailPage.accessPanel.serviceConnectionTitle')}</span>
                            </div>
                            <p className="myapps-section-label-desc">{t('myAppsDetailPage.accessPanel.serviceConnectionDescription')}</p>
                        </div>
                    </div>
                    {databaseEndpoint && databaseEndpointAddress ? (
                        <div className="myapps-service-connection-grid">
                            <div className="myapps-service-connection-card">
                                <div className="myapps-service-connection-title">
                                    {t('myAppsDetailPage.accessPanel.connectionExternalTitle')}
                                </div>
                                <div className="myapps-service-connection-body">
                                    {nonWebConnections.map((connection) => (
                                        <Fragment key={connection.key}>
                                            <div className="myapps-service-connection-row">
                                                <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionAddressLabel')}</span>
                                                <span className="myapps-service-connection-value">
                                                    <span className="myapps-service-connection-value-text">{connection.address}</span>
                                                    <button
                                                        className="myapps-creds-copy-btn"
                                                        onClick={() => void copyConnectionValue(connection.address)}
                                                        title={t('myAppsDetailPage.accessPanel.copySuccess')}
                                                        type="button"
                                                    >
                                                        <IconCopy />
                                                    </button>
                                                </span>
                                            </div>
                                            {connection.port !== String(databaseEndpoint.port) ? (
                                                <div className="myapps-service-connection-row">
                                                    <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionPortMappingLabel')}</span>
                                                    <span className="myapps-service-connection-value">
                                                        <span className="myapps-service-connection-value-text">
                                                            {connection.port} → {databaseEndpoint.port}
                                                        </span>
                                                    </span>
                                                </div>
                                            ) : null}
                                        </Fragment>
                                    ))}
                                </div>
                            </div>
                            <div className="myapps-service-connection-card">
                                <div className="myapps-service-connection-title">
                                    {t('myAppsDetailPage.accessPanel.connectionInternalTitle')}
                                </div>
                                <div className="myapps-service-connection-body">
                                    <div className="myapps-service-connection-row">
                                        <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionAddressLabel')}</span>
                                        <span className="myapps-service-connection-value">
                                            <span className="myapps-service-connection-value-text">{databaseEndpointAddress}</span>
                                            <button
                                                className="myapps-creds-copy-btn"
                                                onClick={() => void copyConnectionValue(databaseEndpointAddress)}
                                                title={t('myAppsDetailPage.accessPanel.copySuccess')}
                                                type="button"
                                            >
                                                <IconCopy />
                                            </button>
                                        </span>
                                    </div>
                                    <div className="myapps-service-connection-row">
                                        <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionNetworkLabel')}</span>
                                        <span className="myapps-service-connection-value">
                                            <span className="myapps-service-connection-value-text">
                                                {containerNetwork || t('myAppsDetailPage.accessPanel.connectionNetworkUnknown')}
                                            </span>
                                        </span>
                                    </div>
                                </div>
                            </div>
                        </div>
                    ) : (
                        <div className={`myapps-service-connection-grid ${nonWebConnections.length === 1 ? 'is-single' : ''}`}>
                            {nonWebConnections.map((connection) => (
                                <div className="myapps-service-connection-card" key={connection.key}>
                                    <div className="myapps-service-connection-title">{connection.title}</div>
                                    <div className="myapps-service-connection-body">
                                        <div className="myapps-service-connection-row">
                                            <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionAddressLabel')}</span>
                                            <span className="myapps-service-connection-value">
                                                <span className="myapps-service-connection-value-text">{connection.address}</span>
                                                <button
                                                    className="myapps-creds-copy-btn"
                                                    onClick={() => void copyConnectionValue(connection.address)}
                                                    title={t('myAppsDetailPage.accessPanel.copySuccess')}
                                                    type="button"
                                                >
                                                    <IconCopy />
                                                </button>
                                            </span>
                                        </div>
                                        <div className="myapps-service-connection-row">
                                            <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionHostLabel')}</span>
                                            <span className="myapps-service-connection-value">
                                                <span className="myapps-service-connection-value-text">{connection.host}</span>
                                            </span>
                                        </div>
                                        <div className="myapps-service-connection-row">
                                            <span className="myapps-service-connection-label">{t('myAppsDetailPage.accessPanel.connectionPortLabel')}</span>
                                            <span className="myapps-service-connection-value">
                                                <span className="myapps-service-connection-value-text">{connection.port}</span>
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            ) : null}

            {(serviceAccessCards.length > 0 || accountEntries.length > 0 || (!showAccessTables && Boolean(data?.credentials?.length || data?.cli_commands?.length || data?.credential_login_help))) ? (
                <div className="myapps-creds-section">
                    <div className="myapps-creds-section-head">
                        <div className="myapps-section-label-bar">
                            <span className="myapps-section-label-indicator" />
                            <span className="myapps-section-label-text">{combinedSectionTitle}</span>
                        </div>
                    </div>
                    {!showAccessTables && (data?.credentials?.length || data?.cli_commands?.length) ? (
                        <div className="myapps-access-entry-grid is-single">
                            <MyAppCredentials
                                appId={appId}
                                credentials={data.credentials ?? []}
                                cliCommands={data.cli_commands ?? []}
                                onCopy={copyTextWithFallback}
                                onCopyFeedback={success => setFeedback({ severity: success ? 'success' : 'error', message: t(`myAppsDetailPage.accessPanel.copy${success ? 'Success' : 'Failed'}`) })}
                            />
                        </div>
                    ) : null}
                    {serviceAccessCards.length > 0 ? (
                        <div className={`myapps-access-entry-grid ${serviceAccessCards.length === 1 ? 'is-single' : ''}`}>
                            {serviceAccessCards.map((card) => {
                                const isAdminCard = card.tone === 'admin'
                                return (
                                    <div className={`myapps-access-entry-card ${isAdminCard ? 'is-admin' : 'is-app'}`} key={card.key}>
                                        <div className="myapps-access-entry-card-main">
                                            <div className={`myapps-access-entry-icon ${isAdminCard ? 'is-admin' : 'is-app'}`}>
                                                {isAdminCard ? <IconEntryAdmin /> : <IconEntryApp />}
                                            </div>
                                            <div className="myapps-access-entry-content">
                                                <div className="myapps-access-entry-title-row">
                                                    <div className="myapps-access-entry-title">{card.title}</div>
                                                </div>
                                                <div className="myapps-access-entry-link-row">
                                                    <span className="myapps-access-entry-subtitle">{card.subtitle}</span>
                                                    <a className="myapps-access-entry-link" href={card.url} rel="noreferrer" target="_blank">
                                                        {card.url}
                                                    </a>
                                                </div>
                                                <div className="myapps-access-entry-actions">
                                                    <button className="myapps-access-entry-copy-btn" onClick={() => void copyConnectionValue(card.url)} title={t('myAppsDetailPage.accessPanel.copySuccess')} type="button">
                                                        <IconCopy />
                                                    </button>
                                                    <a
                                                        aria-label={card.url}
                                                        className="myapps-access-entry-action"
                                                        href={card.url}
                                                        rel="noreferrer"
                                                        target="_blank"
                                                        title={card.url}
                                                    >
                                                        <IconOpenLink />
                                                    </a>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                )
                            })}
                        </div>
                    ) : null}
                    {accountEntries.length > 0 ? (
                        <div className="myapps-access-entry-grid is-single">
                            <section className="myapps-access-entry-card myapps-login-credentials">
                                <div className="myapps-access-entry-card-main">
                                    <div className="myapps-access-entry-icon myapps-runtime-credential-icon"><KeyRound size={18} /></div>
                                    <div className="myapps-access-entry-content">
                                        <div className="myapps-access-entry-title-row">
                                            <div className="myapps-access-entry-title">{t('myAppsDetailPage.accessPanel.loginCredentialsTitle')}</div>
                                        </div>
                                        <div className="myapps-creds-rows">
                                            {accountEntries.map((entry) => (
                                                <div className="myapps-creds-row" key={entry.key}>
                                                    <label className="myapps-creds-label">{formatAccountLabel(entry.key, t)}</label>
                                                    <span className="myapps-creds-value">
                                                        <span className="myapps-creds-value-text">
                                                            {entry.isPassword && !visibleCredKeys.has(entry.key)
                                                                ? <span className="myapps-creds-dots">{'•'.repeat(10)}</span>
                                                                : entry.value}
                                                        </span>
                                                        <span className="myapps-creds-actions">
                                                            {entry.isPassword ? (
                                                                <button className="myapps-creds-eye-btn" onClick={() => {
                                                                    setVisibleCredKeys((prev) => {
                                                                        const next = new Set(prev)
                                                                        if (next.has(entry.key)) next.delete(entry.key)
                                                                        else next.add(entry.key)
                                                                        return next
                                                                    })
                                                                }} title={visibleCredKeys.has(entry.key) ? t('myAppsDetailPage.accessPanel.hidePlainText') : t('myAppsDetailPage.accessPanel.showPlainText')} type="button">
                                                                    {visibleCredKeys.has(entry.key) ? <IconEyeOff /> : <IconEye />}
                                                                </button>
                                                            ) : null}
                                                            <button className="myapps-creds-copy-btn" onClick={async () => {
                                                                try {
                                                                    await copyTextWithFallback(entry.value)
                                                                    setFeedback({ severity: 'success', message: t('myAppsDetailPage.accessPanel.copySuccess') })
                                                                } catch {
                                                                    setFeedback({ severity: 'error', message: t('myAppsDetailPage.accessPanel.copyFailed') })
                                                                }
                                                            }} title={t('myAppsDetailPage.accessPanel.copySuccess')} type="button">
                                                                <IconCopy />
                                                            </button>
                                                        </span>
                                                    </span>
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                </div>
                            </section>
                        </div>
                    ) : null}
                    {!showAccessTables && data?.credential_login_help ? (
                        <p className="myapps-login-help" role="note"><Info size={14} aria-hidden="true" /><span>{data.credential_login_help}</span></p>
                    ) : null}
                </div>
            ) : null}

            <SurfaceDialog
                fullWidth
                maxWidth="md"
                onClose={handleCloseBindDialog}
                open={isBindDialogOpen}
                scope="content"
                scopeRect={scopeRect ?? null}
                contentStrategy="viewport-fixed"
                darkMode={isDarkMode}
                sx={{
                    zIndex: 1510,
                    '& .MuiDialog-container': {
                        alignItems: 'flex-start',
                        justifyContent: 'center',
                        pt: { xs: 3, md: 3 },
                        pb: { xs: 1.5, md: 2.5 },
                    },
                }}
                paperSx={{
                    width: { xs: 'min(100%, 780px)', md: 'min(780px, calc(100% - 20px))' },
                    maxWidth: '780px',
                    borderRadius: 0,
                    backgroundColor: palette.dialogBg,
                    color: palette.text,
                    border: `1px solid ${palette.borderStrong}`,
                    boxShadow: isDarkMode ? '0 24px 64px rgba(2,6,23,0.56)' : '0 16px 40px rgba(15,23,42,0.16)',
                    '--myapps-detail-surface': palette.dialogBg,
                    '--myapps-detail-surface-soft': isDarkMode ? '#111827' : '#f8f9fc',
                    '--myapps-detail-border': isDarkMode ? 'rgba(71, 85, 105, 0.52)' : '#eef2f7',
                    '--myapps-detail-border-strong': isDarkMode ? 'rgba(71, 85, 105, 0.82)' : '#ced4da',
                    '--myapps-detail-text': palette.text,
                    '--myapps-detail-text-strong': palette.text,
                    '--myapps-detail-muted': isDarkMode ? '#94a3b8' : '#6c757d',
                    '--myapps-detail-subtle': isDarkMode ? '#94a3b8' : '#98a6ad',
                    '--myapps-detail-choice-bg': isDarkMode ? '#111827' : '#ffffff',
                    '--myapps-detail-choice-border': isDarkMode ? 'rgba(71, 85, 105, 0.82)' : '#d7dee9',
                    '--myapps-detail-choice-ring': isDarkMode
                        ? 'inset 0 0 0 1px rgba(255, 255, 255, 0.03)'
                        : 'inset 0 0 0 1px rgba(255, 255, 255, 0.65)',
                    '--myapps-detail-form-field-bg': isDarkMode ? '#0f172a' : '#ffffff',
                    '--myapps-detail-form-field-border': isDarkMode ? 'rgba(71, 85, 105, 0.88)' : '#c3cfdd',
                    '--myapps-detail-form-field-shadow': isDarkMode
                        ? 'inset 0 0 0 1px rgba(148, 163, 184, 0.12)'
                        : 'inset 0 0 0 1px rgba(148, 163, 184, 0.12)',
                    '--myapps-detail-form-panel-border': isDarkMode ? 'rgba(71, 85, 105, 0.82)' : '#d7dee9',
                    '--myapps-detail-form-panel-shadow': isDarkMode
                        ? 'inset 0 0 0 1px rgba(148, 163, 184, 0.08)'
                        : 'inset 0 0 0 1px rgba(148, 163, 184, 0.08)',
                }}
            >
                <Box sx={{ px: { xs: 2, md: 2.5 }, py: { xs: 1.75, md: 2 }, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.dialogBg, display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexShrink: 0 }}>
                    <Typography sx={{ fontSize: { xs: 18, md: 20 }, fontWeight: 600, color: palette.text }}>
                        {bindDialogProxyId !== null ? t('myAppsDetailPage.accessPanel.editBindTitle') : t('myAppsDetailPage.accessPanel.bindNewTitle')}
                    </Typography>
                    <IconButton disabled={isBindDialogSubmitting} onClick={handleCloseBindDialog} size="small" sx={{ color: palette.subtleText, borderRadius: 0 }}>
                        <svg fill="currentColor" height="18" viewBox="0 0 24 24" width="18"><path d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z" /></svg>
                    </IconButton>
                </Box>
                <Box sx={{ px: { xs: 2, md: 2.5 }, py: 1.125, overflowY: 'auto', maxHeight: '65vh', backgroundColor: palette.dialogBg }}>
                    <div className="myapps-bind-dialog-form">
                        {showComposeTargetSelector && !bindDialogTarget ? (
                            <div className="myapps-bind-target-group">
                                <div className="myapps-domain-field myapps-bind-target-field-block">
                                    <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                        {t('myAppsDetailPage.accessPanel.proxyTargetTitle')}
                                        <span className="myapps-field-required">*</span>
                                    </label>
                                    {containerOptions.length > 0 ? (
                                        <>
                                            <div className="myapps-bind-target-inline-grid myapps-access-editor-enter">
                                                <div className="myapps-bind-target-field">
                                                    <select
                                                        className="form-select myapps-access-target-select"
                                                        aria-label={t('myAppsDetailPage.accessPanel.targetContainerLabel')}
                                                        onChange={(event) => setSelectedContainerName(event.target.value)}
                                                        title={t('myAppsDetailPage.accessPanel.targetContainerLabel')}
                                                        value={selectedContainerName}
                                                    >
                                                        {containerOptions.map((candidate) => (
                                                            <option key={candidate.container_name} value={candidate.container_name}>{candidate.container_name}</option>
                                                        ))}
                                                    </select>
                                                </div>

                                                <div className="myapps-bind-target-field">
                                                    <select
                                                        className="form-select myapps-access-target-select"
                                                        aria-label={t('myAppsDetailPage.accessPanel.targetPortLabel')}
                                                        onChange={(event) => setSelectedTargetPort(event.target.value)}
                                                        title={t('myAppsDetailPage.accessPanel.targetPortLabel')}
                                                        value={selectedTargetPort}
                                                    >
                                                        {selectedContainerCandidates.map((candidate) => (
                                                            <option
                                                                key={getCandidateKey(candidate.forward_host, candidate.forward_port)}
                                                                value={String(candidate.forward_port)}
                                                            >
                                                                {candidate.forward_port}
                                                            </option>
                                                        ))}
                                                    </select>
                                                </div>

                                                <div className="myapps-bind-target-field">
                                                    <select
                                                        className="form-select myapps-access-target-select"
                                                        aria-label={t('myAppsDetailPage.accessPanel.schemeLabel')}
                                                        onChange={(event) => setSelectedScheme(event.target.value === 'https' ? 'https' : 'http')}
                                                        title={t('myAppsDetailPage.accessPanel.schemeLabel')}
                                                        value={selectedScheme}
                                                    >
                                                        <option value="http">{t('myAppsDetailPage.accessPanel.schemeHttpDescription')}</option>
                                                        <option value="https">{t('myAppsDetailPage.accessPanel.schemeHttpsDescription')}</option>
                                                    </select>
                                                </div>
                                            </div>
                                            <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.proxyTargetDescription')}</p>
                                        </>
                                    ) : (
                                        <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.composeDefinitionRequired')}</p>
                                    )}
                                </div>
                            </div>
                        ) : null}

                        <div className="myapps-domain-field">
                            <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                {t('myAppsDetailPage.accessPanel.domainInputLabel')}
                                <span className="myapps-field-required">*</span>
                            </label>
                            {usesChipDomainEditor ? (
                                <div
                                    className="myapps-domain-chip-box myapps-domain-chip-box-editlike"
                                    onClick={(e) => (e.currentTarget.querySelector('input') as HTMLInputElement | null)?.focus()}
                                >
                                    {bindDialogDomains.map((domain, index) => (
                                        <span className="myapps-domain-chip-item" key={`${domain}-${index}`}>
                                            <span className="myapps-domain-chip-item-text">{domain}</span>
                                            {renderBindDomainStatus(domain, true)}
                                            <button
                                                className="myapps-domain-chip-item-remove"
                                                disabled={isBindDialogSubmitting}
                                                onClick={(event) => {
                                                    event.preventDefault()
                                                    event.stopPropagation()
                                                    removeBindDialogDomainAt(index)
                                                }}
                                                title={t('myAppsDetailPage.accessPanel.deleteDomain')}
                                                type="button"
                                            >
                                                <svg fill="currentColor" height="12" viewBox="0 0 24 24" width="12"><path d="M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z" /></svg>
                                            </button>
                                        </span>
                                    ))}
                                    <input
                                        className="myapps-domain-chip-input myapps-domain-chip-input-inline"
                                        disabled={isBindDialogSubmitting || !canAppendBindDialogDomain}
                                        onBlur={commitPendingBindDialogDomain}
                                        onChange={(e) => {
                                            setBindDialogDomainInput(e.target.value)
                                            if (bindDialogDomainInputError) setBindDialogDomainInputError(null)
                                        }}
                                        onKeyDown={(event) => {
                                            if (event.key === 'Enter' || event.key === ',') {
                                                event.preventDefault()
                                                commitPendingBindDialogDomain()
                                                return
                                            }

                                            if (event.key === 'Backspace' && !bindDialogDomainInput && bindDialogDomains.length) {
                                                event.preventDefault()
                                                removeBindDialogDomainAt(bindDialogDomains.length - 1)
                                            }
                                        }}
                                        placeholder={canAppendBindDialogDomain ? t('myAppsDetailPage.accessPanel.domainExample') : ''}
                                        value={bindDialogDomainInput}
                                    />
                                </div>
                            ) : (
                                <div
                                    className="myapps-domain-chip-box"
                                    onClick={(e) => (e.currentTarget.querySelector('input') as HTMLInputElement | null)?.focus()}
                                >
                                    <div className="myapps-domain-chip-field">
                                        {bindDialogDomainInput ? (
                                            <span aria-hidden="true" className="myapps-domain-chip-mirror">
                                                {bindDomainHasSuffix
                                                    ? bindDialogDomainInput.slice(0, bindDialogDomainInput.length - bindDomainSuffix.length)
                                                    : bindDialogDomainInput}
                                                {bindDomainHasSuffix ? (
                                                    <span className="myapps-domain-chip-mirror-suffix">{bindDomainSuffix}</span>
                                                ) : null}
                                            </span>
                                        ) : null}
                                        <input
                                            className={`myapps-domain-chip-input${bindDialogDomainInput ? ' myapps-domain-chip-input-masked' : ''}`}
                                            disabled={isBindDialogSubmitting}
                                            onBlur={() => {
                                                const raw = bindDialogDomainInput.trim()
                                                if (!raw) {
                                                    setBindDialogDomainInputError(null)
                                                    return
                                                }
                                                setBindDialogDomainInputError(validateDomainDraft(raw))
                                            }}
                                            onChange={(e) => {
                                                setBindDialogDomainInput(e.target.value)
                                                if (bindDialogDomainInputError) setBindDialogDomainInputError(null)
                                            }}
                                            placeholder={t('myAppsDetailPage.accessPanel.domainExample')}
                                            value={bindDialogDomainInput}
                                        />
                                        {renderBindDomainStatus(bindDialogDomainInput)}
                                    </div>
                                </div>
                            )}
                            {bindDialogDomainInputError ? (
                                <p className="myapps-domain-chip-helper" style={{ color: palette.danger }}>{bindDialogDomainInputError}</p>
                            ) : null}
                            {!isEditingBinding ? <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.domainInputHelper')}</p> : null}
                        </div>
                        <div className="myapps-bind-cert-section" ref={certSectionRef}>
                            <div className="myapps-bind-cert-switch">
                                <div className="myapps-bind-https-label">
                                    <span className="myapps-bind-https-label-title">{t('myAppsDetailPage.accessPanel.sslCertScheme')}</span>
                                    <span className="myapps-bind-https-label-desc">{t(requireHttps ? 'myAppsDetailPage.accessPanel.sslCertRequiredHelper' : 'myAppsDetailPage.accessPanel.sslCertSwitchHelper')}</span>
                                </div>
                                <Switch
                                    checked={requireHttps ? true : bindDialogSslEnabled}
                                    disabled={isBindDialogSubmitting || requireHttps}
                                    onChange={(e) => {
                                        if (requireHttps) return
                                        const enabled = e.target.checked
                                        setBindDialogSslEnabled(enabled)
                                        if (enabled && bindDialogCertId === null) {
                                            setBindDialogCertAction('letsencrypt')
                                        }
                                    }}
                                    size="small"
                                />
                            </div>
                            {(requireHttps || bindDialogSslEnabled) ? (
                                <>
                                    <div className="myapps-bind-cert-choice-grid myapps-bind-cert-choice-grid-three">
                                        <button
                                            className={`myapps-bind-cert-choice ${bindDialogCertAction === 'letsencrypt' ? 'is-active' : ''}`}
                                            disabled={isBindDialogSubmitting}
                                            onClick={() => setBindDialogCertAction('letsencrypt')}
                                            type="button"
                                        >
                                            <span className="myapps-bind-cert-choice-badge">{t('myAppsDetailPage.accessPanel.recommendedLabel')}</span>
                                            <div className="myapps-bind-cert-choice-title-row">
                                                <svg fill="currentColor" height="14" viewBox="0 0 24 24" width="14" style={{ flexShrink: 0 }}><path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 4l5 2.18V11c0 3.5-2.33 6.79-5 7.93-2.67-1.14-5-4.43-5-7.93V7.18L12 5zm-1 3v4h2V8h-2zm0 5v2h2v-2h-2z" /></svg>
                                                <span>{t('myAppsDetailPage.accessPanel.certApplyTitle')}</span>
                                            </div>
                                            <span className="myapps-bind-cert-choice-desc">{t('myAppsDetailPage.accessPanel.certApplyCardHint')}</span>
                                        </button>
                                        <button
                                            className={`myapps-bind-cert-choice ${bindDialogCertAction === 'existing' ? 'is-active' : ''}`}
                                            disabled={isBindDialogSubmitting}
                                            onClick={() => setBindDialogCertAction('existing')}
                                            type="button"
                                        >
                                            <div className="myapps-bind-cert-choice-title-row">
                                                <IconCertExisting />
                                                <span>{t('myAppsDetailPage.accessPanel.certExistingTitle')}</span>
                                            </div>
                                            <span className="myapps-bind-cert-choice-desc">{t('myAppsDetailPage.accessPanel.certExistingHint')}</span>
                                        </button>
                                        <button
                                            className={`myapps-bind-cert-choice ${bindDialogCertAction === 'upload' ? 'is-active' : ''}`}
                                            disabled={isBindDialogSubmitting}
                                            onClick={() => setBindDialogCertAction('upload')}
                                            type="button"
                                        >
                                            <div className="myapps-bind-cert-choice-title-row">
                                                <svg fill="currentColor" height="14" viewBox="0 0 24 24" width="14" style={{ flexShrink: 0 }}><path d="M9 16h6v-6h4l-7-7-7 7h4v6zm-4 2h14v2H5v-2z" /></svg>
                                                <span>{t('myAppsDetailPage.accessPanel.certUploadTitle')}</span>
                                            </div>
                                            <span className="myapps-bind-cert-choice-desc">{t('myAppsDetailPage.accessPanel.certUploadCardHint')}</span>
                                        </button>
                                    </div>
                                    {bindDialogCertAction === 'existing' ? (
                                        <div className="myapps-bind-cert-subform myapps-bind-cert-subform-panel">
                                            <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                                {t('myAppsDetailPage.accessPanel.relatedExistingCertLabel')}
                                                <span className="myapps-field-required">*</span>
                                            </label>
                                            <select
                                                className="myapps-bind-cert-select"
                                                disabled={isBindDialogSubmitting}
                                                value={String(bindDialogCertId ?? 'none')}
                                                onChange={(e) => setBindDialogCertId(e.target.value === 'none' ? null : Number(e.target.value))}
                                            >
                                                <option value="none">{t('myAppsDetailPage.accessPanel.selectCertPlaceholder')}</option>
                                                {availableCertificates.map((cert) => (
                                                    <option key={cert.id} value={cert.id}>
                                                        {formatCertificateLabel(cert, i18n.resolvedLanguage ?? 'en', t) || `#${cert.id}`}
                                                    </option>
                                                ))}
                                            </select>
                                        </div>
                                    ) : null}
                                    {bindDialogCertAction === 'letsencrypt' && (
                                        <div className="myapps-bind-cert-subform myapps-bind-cert-subform-panel myapps-bind-cert-subform-le">
                                            <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                                {t('myAppsDetailPage.accessPanel.certificateEmailLabel')}
                                                <span className="myapps-field-required">*</span>
                                            </label>
                                            <div
                                                className="myapps-domain-chip-box"
                                                onClick={(e) => (e.currentTarget.querySelector('input') as HTMLInputElement | null)?.focus()}
                                            >
                                                <input
                                                    className="myapps-domain-chip-input"
                                                    disabled={isBindDialogSubmitting}
                                                    placeholder="admin@example.com"
                                                    type="email"
                                                    value={certificateEmail}
                                                    onChange={(e) => setCertificateEmail(e.target.value)}
                                                />
                                            </div>
                                            <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.certificateEmailHint')}</p>
                                        </div>
                                    )}
                                    {bindDialogCertAction === 'upload' && (
                                        <div className="myapps-bind-cert-subform myapps-bind-cert-subform-panel">
                                            <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                                {t('myAppsDetailPage.accessPanel.customCertName')}
                                                <span className="myapps-field-required">*</span>
                                            </label>
                                            <div
                                                className="myapps-domain-chip-box"
                                                onClick={(e) => (e.currentTarget.querySelector('input') as HTMLInputElement | null)?.focus()}
                                            >
                                                <input
                                                    className="myapps-domain-chip-input"
                                                    disabled={isBindDialogSubmitting}
                                                    placeholder="my-site.com"
                                                    value={customCertName}
                                                    onChange={(e) => {
                                                        setIsCustomCertNameAuto(false)
                                                        setCustomCertName(e.target.value)
                                                    }}
                                                />
                                            </div>
                                            <div className="myapps-bind-cert-upload-grid">
                                                <div className="myapps-bind-cert-upload-field">
                                                    <div className="myapps-bind-cert-upload-head">
                                                        <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                                            {t('myAppsDetailPage.accessPanel.customCertKey')}
                                                            <span className="myapps-field-required">*</span>
                                                        </label>
                                                        <button
                                                            className="myapps-bind-upload-btn"
                                                            disabled={isBindDialogSubmitting}
                                                            onClick={() => customCertKeyFileRef.current?.click()}
                                                            title={t('myAppsDetailPage.accessPanel.uploadFile')}
                                                            type="button"
                                                        >
                                                            <IconUploadFile />
                                                        </button>
                                                        <input
                                                            accept=".pem,.key,.crt,.cer,.txt"
                                                            hidden
                                                            onChange={(event) => void handlePemFilePick(event, setCustomCertKeyPem)}
                                                            ref={customCertKeyFileRef}
                                                            type="file"
                                                        />
                                                    </div>
                                                    <div
                                                        className="myapps-domain-chip-box myapps-bind-cert-textarea-shell"
                                                        onClick={(e) => (e.currentTarget.querySelector('textarea') as HTMLTextAreaElement | null)?.focus()}
                                                    >
                                                        <textarea
                                                            className="myapps-domain-chip-input myapps-bind-cert-textarea"
                                                            disabled={isBindDialogSubmitting}
                                                            placeholder="-----BEGIN PRIVATE KEY-----"
                                                            rows={4}
                                                            value={customCertKeyPem}
                                                            onChange={(e) => setCustomCertKeyPem(e.target.value)}
                                                        />
                                                    </div>
                                                </div>
                                                <div className="myapps-bind-cert-upload-field">
                                                    <div className="myapps-bind-cert-upload-head">
                                                        <label className="myapps-domain-field-label" style={{ color: palette.text }}>
                                                            {t('myAppsDetailPage.accessPanel.customCertPem')}
                                                            <span className="myapps-field-required">*</span>
                                                        </label>
                                                        <button
                                                            className="myapps-bind-upload-btn"
                                                            disabled={isBindDialogSubmitting}
                                                            onClick={() => customCertPemFileRef.current?.click()}
                                                            title={t('myAppsDetailPage.accessPanel.uploadFile')}
                                                            type="button"
                                                        >
                                                            <IconUploadFile />
                                                        </button>
                                                        <input
                                                            accept=".pem,.crt,.cer,.txt"
                                                            hidden
                                                            onChange={(event) => void handlePemFilePick(event, setCustomCertPem)}
                                                            ref={customCertPemFileRef}
                                                            type="file"
                                                        />
                                                    </div>
                                                    <div
                                                        className="myapps-domain-chip-box myapps-bind-cert-textarea-shell"
                                                        onClick={(e) => (e.currentTarget.querySelector('textarea') as HTMLTextAreaElement | null)?.focus()}
                                                    >
                                                        <textarea
                                                            className="myapps-domain-chip-input myapps-bind-cert-textarea"
                                                            disabled={isBindDialogSubmitting}
                                                            placeholder="-----BEGIN CERTIFICATE-----"
                                                            rows={4}
                                                            value={customCertPem}
                                                            onChange={(e) => setCustomCertPem(e.target.value)}
                                                        />
                                                    </div>
                                                </div>
                                            </div>
                                            <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.uploadCertHint')}</p>
                                            <p className="myapps-domain-chip-helper">{t('myAppsDetailPage.accessPanel.customCertPassphraseHint')}</p>
                                            <div className="myapps-bind-cert-upload-field">
                                                <div className="myapps-bind-cert-upload-head">
                                                    <label className="myapps-domain-field-label" style={{ color: palette.text }}>{t('myAppsDetailPage.accessPanel.customCertIntermediate')}</label>
                                                    <button
                                                        className="myapps-bind-upload-btn"
                                                        disabled={isBindDialogSubmitting}
                                                        onClick={() => customCertIntermediateFileRef.current?.click()}
                                                        title={t('myAppsDetailPage.accessPanel.uploadFile')}
                                                        type="button"
                                                    >
                                                        <IconUploadFile />
                                                    </button>
                                                    <input
                                                        accept=".pem,.crt,.cer,.txt"
                                                        hidden
                                                        onChange={(event) => void handlePemFilePick(event, setCustomCertIntermediate)}
                                                        ref={customCertIntermediateFileRef}
                                                        type="file"
                                                    />
                                                </div>
                                                <div
                                                    className="myapps-domain-chip-box myapps-bind-cert-textarea-shell"
                                                    onClick={(e) => (e.currentTarget.querySelector('textarea') as HTMLTextAreaElement | null)?.focus()}
                                                >
                                                    <textarea
                                                        className="myapps-domain-chip-input myapps-bind-cert-textarea"
                                                        disabled={isBindDialogSubmitting}
                                                        placeholder="-----BEGIN CERTIFICATE-----"
                                                        rows={3}
                                                        value={customCertIntermediate}
                                                        onChange={(e) => setCustomCertIntermediate(e.target.value)}
                                                    />
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                    <div className="myapps-bind-cert-switch myapps-bind-force-https-switch">
                                        <div className="myapps-bind-https-label">
                                            <span className="myapps-bind-https-label-title">{t('myAppsDetailPage.accessPanel.forceHttpsLabel')}</span>
                                            <span className="myapps-bind-https-label-desc">{t('myAppsDetailPage.accessPanel.forceHttpsHelper')}</span>
                                        </div>
                                        <Switch
                                            checked={requireHttps ? true : bindDialogForceHttps}
                                            disabled={isBindDialogSubmitting || requireHttps || (bindDialogCertAction === 'existing' && bindDialogCertId === null)}
                                            onChange={(e) => {
                                                if (requireHttps) return
                                                setBindDialogForceHttps(e.target.checked)
                                            }}
                                            size="small"
                                        />
                                    </div>
                                </>
                            ) : null}
                        </div>
                    </div>
                </Box>
                <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, px: 2.5, py: 1.5, borderTop: `1px solid ${palette.divider}`, backgroundColor: palette.dialogBg }}>
                    <Button
                        disabled={isBindDialogSubmitting}
                        onClick={handleCloseBindDialog}
                        sx={{
                            minWidth: 84, borderRadius: 0, boxShadow: 'none',
                            border: `1px solid ${palette.borderStrong}`,
                            backgroundColor: palette.actionBg, color: palette.subtleText,
                            '&:hover': { backgroundColor: palette.actionHover, color: palette.text, boxShadow: 'none' },
                        }}
                    >
                        {t('myAppsDetailPage.accessPanel.cancel')}
                    </Button>
                    <Button
                        disabled={isBindDialogSubmitting || !canSubmitBindDialogWithTarget}
                        onClick={() => void handleBindDialogSubmit()}
                        sx={{ minWidth: 112, borderRadius: 0, boxShadow: 'none', '&:hover': { boxShadow: 'none' } }}
                        variant="contained"
                    >
                        {isBindDialogSubmitting
                            ? <><CircularProgress color="inherit" size={16} sx={{ mr: 0.75 }} />{t('myAppsDetailPage.accessPanel.processing')}</>
                            : t('myAppsDetailPage.accessPanel.saveConfig')}
                    </Button>
                </Box>
            </SurfaceDialog>

            {showAccessTables && showCredentialsDialog && canOpenCredentials && <SurfaceDialog
                open
                onClose={() => { setShowCredentialsDialog(false); setCredentialsDialogRoles(null) }}
                aria-labelledby={`myapps-credentials-title-${appId}`}
                scope="content"
                scopeRect={scopeRect ?? null}
                contentStrategy="viewport-fixed"
                darkMode={isDarkMode}
                sx={{ zIndex: 1510, '& .MuiDialog-container': { alignItems: 'flex-start', justifyContent: 'center', pt: 3, pb: { xs: 1.5, md: 2.5 } } }}
                paperSx={{
                    maxWidth: '820px', width: '100%', borderRadius: 0,
                    backgroundColor: palette.dialogBg, color: palette.text, border: `1px solid ${palette.borderStrong}`,
                    boxShadow: isDarkMode ? '0 24px 64px rgba(2,6,23,0.56)' : '0 16px 40px rgba(15,23,42,0.16)',
                }}
            >
                <div className={`myapps-access-dialog-surface myapps-access-credentials-surface${isDarkMode ? ' is-dark' : ''}`}>
                    <Box sx={{ px: 2.25, py: 1.5, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
                        <Typography id={`myapps-credentials-title-${appId}`} component="h2" sx={{ fontSize: 16, fontWeight: 700, color: palette.text }}>
                            {t('myAppsDetailPage.accessPanel.credentialsViewTitle')}
                        </Typography>
                        <IconButton aria-label={t('myAppsDetailPage.accessPanel.closeCredentials')} onClick={() => { setShowCredentialsDialog(false); setCredentialsDialogRoles(null) }} size="small">
                            <X size={16} />
                        </IconButton>
                    </Box>
                    <Box sx={{ px: 2.25, py: 2, backgroundColor: palette.dialogBg, display: 'grid', gap: 2, maxHeight: '60vh', overflowY: 'auto' }}>
                        {[
                            { key: 'initial', title: t('myAppsDetailPage.accessPanel.runtimeCredentials.title'), credentials: initialCredentials, cliCommands: data?.cli_commands ?? [], note: credentialNote(initialCredentials) },
                            { key: 'login', title: t('myAppsDetailPage.accessPanel.loginCredentialsTitle'), credentials: loginCredentials, cliCommands: [], note: credentialNote(loginCredentials) ?? (initialCredentials.length ? t('myAppsDetailPage.accessPanel.loginAfterInitialHint') : null) },
                        ].filter(group => group.credentials.length || group.cliCommands.length).map(group => (
                            <MyAppCredentials appId={appId} credentials={group.credentials} cliCommands={group.cliCommands}
                                key={group.key} title={group.title} note={group.note}
                                onCopy={copyTextWithFallback}
                                onCopyFeedback={success => setFeedback({ severity: success ? 'success' : 'error', message: t(`myAppsDetailPage.accessPanel.copy${success ? 'Success' : 'Failed'}`) })} />
                        ))}
                    </Box>
                    <Box sx={{ px: 2.25, py: 1.25, display: 'flex', justifyContent: 'flex-end', borderTop: `1px solid ${palette.divider}`, backgroundColor: palette.dialogBg }}>
                        <Button variant="outlined" onClick={() => { setShowCredentialsDialog(false); setCredentialsDialogRoles(null) }} sx={{ borderRadius: 0 }}>
                            {t('myAppsDetailPage.accessPanel.dismissCredentials')}
                        </Button>
                    </Box>
                </div>
            </SurfaceDialog>}

            <SurfaceDialog
                onClose={() => { if (!isDeleting) setShowDeleteConfirm(false) }}
                open={showDeleteConfirm}
                aria-labelledby="myapps-delete-domain-title"
                aria-describedby={['myapps-delete-domain-description', deleteImpact && 'myapps-delete-domain-impact', deleteRebuildHint && 'myapps-delete-domain-rebuild'].filter(Boolean).join(' ')}
                scope="content"
                scopeRect={scopeRect ?? null}
                contentStrategy="viewport-fixed"
                darkMode={isDarkMode}
                sx={{
                    zIndex: 1510,
                    '& .MuiDialog-container': {
                        alignItems: 'flex-start',
                        justifyContent: 'center',
                        pt: { xs: 3, md: 3 },
                        pb: { xs: 1.5, md: 2.5 },
                    },
                }}
                paperSx={{
                    maxWidth: '560px',
                    borderRadius: 0,
                    backgroundColor: palette.dialogBg,
                    color: palette.text,
                    border: `1px solid ${palette.borderStrong}`,
                    boxShadow: isDarkMode ? '0 24px 64px rgba(2,6,23,0.56)' : '0 16px 40px rgba(15,23,42,0.16)',
                }}
            >
                <Box sx={{ px: 2.25, py: 1.5, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft }}>
                    <Typography id="myapps-delete-domain-title" component="h2" sx={{ fontSize: 16, fontWeight: 700, color: palette.text }}>
                        {t('myAppsDetailPage.accessPanel.deleteConfirmTitle')}
                    </Typography>
                </Box>
                <Box sx={{ px: 2.25, py: 2, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.dialogBg }}>
                    <Typography id="myapps-delete-domain-description" sx={{ fontSize: 14, lineHeight: 1.65, color: palette.text, overflowWrap: 'anywhere' }}>
                        {t(needsDeleteFallback || !deletingRootBinding
                            ? 'myAppsDetailPage.accessPanel.deleteConfirmDescription'
                            : currentDomains.length > 1
                                ? 'myAppsDetailPage.accessPanel.deleteRootUrlBinding'
                                : 'myAppsDetailPage.accessPanel.deleteRootUrlCurrent')}
                    </Typography>
                    <Box sx={{ mt: 1, px: 1.25, py: 1, border: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft, display: 'grid', gap: 0.55 }}>
                        {(currentDomains.length ? currentDomains : ['-']).map(domain => (
                            <Box key={domain} sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                                <Box component="span" aria-hidden="true" sx={{ width: 5, height: 5, borderRadius: '50%', backgroundColor: palette.accent, flexShrink: 0 }} />
                                <Typography component="span" sx={{ fontSize: 13.5, lineHeight: 1.55, color: palette.text, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', overflowWrap: 'anywhere' }}>
                                    {domain}
                                </Typography>
                            </Box>
                        ))}
                    </Box>
                    {deleteImpact && <Typography id="myapps-delete-domain-impact" sx={{ ...accessDialogHintTextSx, mt: 0.75 }}>{deleteImpact}</Typography>}
                    {replacementOptions.length > 1 && <Box component="fieldset" disabled={isDeleting} sx={deleteChoiceGroupSx}>
                        <Typography component="legend" sx={deleteChoiceTitleSx}>
                            {t('myAppsDetailPage.accessPanel.deleteRootUrlChoose')}
                        </Typography>
                        {replacementOptions.map(option => <Box component="label" key={option.domain} sx={deleteChoiceRowSx(selectedReplacementDomain === option.domain)}>
                            <Radio size="small" name="myapps-delete-root-replacement" checked={selectedReplacementDomain === option.domain} disabled={isDeleting} onChange={() => setDeleteReplacementDomain(option.domain)} sx={deleteChoiceRadioSx} />
                            <Typography component="span" sx={deleteChoiceLabelSx}>{option.url}</Typography>
                        </Box>)}
                    </Box>}
                    {deleteRebuildHint && <Box id="myapps-delete-domain-rebuild" sx={{ ...accessDialogHintSx, mt: 1.5 }}>
                        <Box sx={{ display: 'flex', flexShrink: 0, mt: '2px', color: palette.warning }}><Info size={15} aria-hidden="true" /></Box>
                        <Typography sx={accessDialogHintTextSx}>{deleteRebuildHint}</Typography>
                    </Box>}
                    {needsDeleteFallback && <Box component="fieldset" disabled={isDeleting} sx={deleteChoiceGroupSx}>
                        <Typography component="legend" sx={deleteChoiceTitleSx}>
                            {t('myAppsDetailPage.accessPanel.deleteDomainAccessHint')}
                        </Typography>
                        {(['publish', 'internal'] as const).filter(option => option === 'internal' || canPublishDeleteFallback).map(option => (
                            <Box component="label" key={option} sx={deleteChoiceRowSx(deleteFallback === option)}>
                                <Radio size="small" name="myapps-delete-domain-fallback" checked={deleteFallback === option} disabled={isDeleting} onChange={() => setDeleteFallback(option)} sx={deleteChoiceRadioSx} />
                                <Box component="span" sx={{ minWidth: 0, display: 'grid' }}>
                                    <Typography component="span" sx={deleteChoiceLabelSx}>
                                        {t(`myAppsDetailPage.accessPanel.${option === 'publish' ? 'deleteDomainPublishTitle' : 'deleteDomainInternalTitle'}`)}
                                    </Typography>
                                    {option === 'publish' && <Typography component="span" sx={accessDialogHintTextSx}>
                                        {t('myAppsDetailPage.accessPanel.deleteDomainPublish')}
                                    </Typography>}
                                </Box>
                            </Box>
                        ))}
                    </Box>}
                    {deleteDialogError && <Alert severity="error" sx={{ mt: 1.5, borderRadius: 0 }}>{deleteDialogError}</Alert>}
                </Box>
                <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, px: 2.25, py: 1.25, backgroundColor: palette.dialogBg }}>
                    <Button
                        disabled={isDeleting}
                        onClick={() => setShowDeleteConfirm(false)}
                        sx={{
                            minWidth: 68, borderRadius: 0, boxShadow: 'none',
                            border: `1px solid ${palette.borderStrong}`,
                            backgroundColor: palette.actionBg, color: palette.subtleText,
                            '&:hover': { backgroundColor: palette.actionHover, color: palette.text, boxShadow: 'none' },
                        }}
                    >
                        {t('myAppsDetailPage.accessPanel.cancel')}
                    </Button>
                    <Button
                        disabled={isDeleting || (needsDeleteFallback && !deleteFallback) || !currentProxyHost}
                        onClick={() => void handleDelete()}
                        sx={{
                            minWidth: 68, borderRadius: 0, boxShadow: 'none',
                            backgroundColor: '#ffbc00', border: '1px solid #ffbc00', color: '#313a46',
                            '&:hover': { backgroundColor: '#e0a700', border: '1px solid #e0a700', boxShadow: 'none' },
                        }}
                        variant="contained"
                    >
                        {isDeleting
                            ? <><CircularProgress color="inherit" size={16} sx={{ mr: 0.75 }} />{t('myAppsDetailPage.accessPanel.processing')}</>
                            : t('myAppsDetailPage.accessPanel.deleteDomain')}
                    </Button>
                </Box>
            </SurfaceDialog>

            <SurfaceDialog
                open={showPortSaveConfirm}
                onClose={() => {
                    if (isPortSaving) return
                    setShowPortSaveConfirm(false)
                    setPortSaveError(null)
                }}
                scope="content"
                scopeRect={scopeRect ?? null}
                contentStrategy="viewport-fixed"
                darkMode={isDarkMode}
                aria-labelledby="myapps-port-save-confirm-title"
                aria-describedby="myapps-port-save-confirm-description"
                sx={{
                    zIndex: 1510,
                    '& .MuiDialog-container': {
                        alignItems: 'flex-start',
                        justifyContent: 'center',
                        pt: 3,
                        pb: { xs: 1.5, md: 2.5 },
                    },
                }}
                paperSx={{
                    maxWidth: '520px',
                    borderRadius: 0,
                    backgroundColor: palette.dialogBg,
                    color: palette.text,
                    border: `1px solid ${palette.borderStrong}`,
                    boxShadow: isDarkMode ? '0 24px 64px rgba(2,6,23,0.56)' : '0 16px 40px rgba(15,23,42,0.16)',
                }}
            >
                <Box sx={{ px: 2.25, py: 1.5, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft }}>
                    <Typography id="myapps-port-save-confirm-title" component="h2" sx={{ fontSize: 16, fontWeight: 700, color: palette.text }}>
                        {t('myAppsDetailPage.accessPanel.portSaveConfirmTitle')}
                    </Typography>
                </Box>
                <Box sx={{ px: 2.25, py: 2, display: 'grid', gap: 1.25, borderBottom: `1px solid ${palette.divider}` }}>
                    <Typography id="myapps-port-save-confirm-description" sx={{ fontSize: 14, lineHeight: 1.65, color: palette.text }}>
                        {t('myAppsDetailPage.accessPanel.portSaveConfirmDescription')}
                    </Typography>
                    {portConfirmSummary.length > 0 && (
                        <Box sx={{ border: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft, maxHeight: 300, overflowY: 'auto' }}>
                            <Box sx={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(58px, auto) 18px minmax(58px, auto)', alignItems: 'center', gap: 1, px: 1.25, py: 0.65, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.panelMuted }}>
                                <Typography component="span" sx={{ fontSize: 12, fontWeight: 600, color: palette.subtleText, whiteSpace: 'nowrap' }}>
                                    {t('myAppsDetailPage.accessPanel.portSummaryService')}
                                </Typography>
                                <Typography component="span" sx={{ fontSize: 12, fontWeight: 600, color: palette.subtleText, textAlign: 'right', whiteSpace: 'nowrap' }}>
                                    {t('myAppsDetailPage.accessPanel.portSummaryBefore')}
                                </Typography>
                                <Box component="span" aria-hidden="true" />
                                <Typography component="span" sx={{ fontSize: 12, fontWeight: 600, color: palette.subtleText, textAlign: 'right', whiteSpace: 'nowrap' }}>
                                    {t('myAppsDetailPage.accessPanel.portSummaryAfter')}
                                </Typography>
                            </Box>
                            {portConfirmSummary.map((change, index) => (
                                <Box
                                    key={change.key}
                                    sx={{
                                        display: 'grid',
                                        gridTemplateColumns: 'minmax(0, 1fr) minmax(58px, auto) 18px minmax(58px, auto)',
                                        alignItems: 'center',
                                        gap: 1,
                                        px: 1.25,
                                        py: 0.75,
                                        minWidth: 0,
                                        borderTop: index === 0 ? 0 : `1px solid ${palette.divider}`,
                                    }}
                                >
                                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, minWidth: 0, overflow: 'hidden' }}>
                                        <Box component="span" aria-hidden="true" sx={{ width: 5, height: 5, borderRadius: '50%', backgroundColor: palette.accent, flexShrink: 0 }} />
                                        <Typography component="span" sx={{ fontSize: 13.5, fontWeight: 600, color: palette.text, whiteSpace: 'nowrap' }}>{change.service}</Typography>
                                        <Typography component="span" sx={{ fontSize: 12.5, color: palette.subtleText, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                            {change.containerPort}/{change.protocol.toUpperCase()}{change.usage ? ` · ${change.usage}` : ''}
                                        </Typography>
                                    </Box>
                                    <Typography component="span" sx={{ fontSize: 12.5, lineHeight: 1.5, color: change.before === null ? palette.subtleText : palette.text, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                        {change.before ?? t('myAppsDetailPage.accessPanel.portNotPublished')}
                                    </Typography>
                                    <Box component="span" aria-hidden="true" sx={{ fontSize: 12.5, color: palette.subtleText, textAlign: 'center' }}>→</Box>
                                    <Typography component="span" sx={{ fontSize: 12.5, fontWeight: 600, lineHeight: 1.5, color: change.after === null ? palette.subtleText : palette.accent, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                        {change.after ?? t('myAppsDetailPage.accessPanel.portNotPublished')}
                                    </Typography>
                                </Box>
                            ))}
                        </Box>
                    )}
                    <Box sx={accessDialogHintSx}>
                        <Box sx={{ display: 'flex', flexShrink: 0, mt: '2px', color: palette.warning }}><Info size={15} aria-hidden="true" /></Box>
                        <Typography sx={accessDialogHintTextSx}>{t('myAppsDetailPage.accessPanel.portSaveRedeployHint')}</Typography>
                    </Box>
                    {portSaveError && <Alert severity="error" sx={{ borderRadius: 0, overflowWrap: 'anywhere' }}>{portSaveError}</Alert>}
                </Box>
                <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, px: 2.25, py: 1.25, backgroundColor: palette.dialogBg }}>
                    <Button
                        disabled={isPortSaving}
                        onClick={() => {
                            setShowPortSaveConfirm(false)
                            setPortSaveError(null)
                        }}
                        sx={{
                            minWidth: 68, borderRadius: 0, boxShadow: 'none',
                            border: `1px solid ${palette.borderStrong}`,
                            backgroundColor: palette.actionBg, color: palette.subtleText,
                            '&:hover': { backgroundColor: palette.actionHover, color: palette.text, boxShadow: 'none' },
                        }}
                    >
                        {t('myAppsDetailPage.accessPanel.cancel')}
                    </Button>
                    <Button
                        variant="contained"
                        disabled={!canSavePortChanges || isPortSaving}
                        onClick={() => {
                            if (!canSavePortChanges || isPortSaving) return
                            void applyPortChanges()
                        }}
                        sx={{ minWidth: 92, borderRadius: 0, boxShadow: 'none', '&:hover': { boxShadow: 'none' } }}
                    >
                        {isPortSaving
                            ? <><CircularProgress color="inherit" size={16} sx={{ mr: 0.75 }} />{t('myAppsDetailPage.accessPanel.processing')}</>
                            : t('myAppsDetailPage.accessPanel.confirmPortSave')}
                    </Button>
                </Box>
            </SurfaceDialog>

            <SurfaceDialog
                open={pendingRootDomain !== null}
                onClose={() => {
                    if (isRootUrlSubmitting) return
                    setPendingRootDomain(null)
                    setRootUrlDialogError(null)
                }}
                scope="content"
                scopeRect={scopeRect ?? null}
                contentStrategy="viewport-fixed"
                darkMode={isDarkMode}
                aria-labelledby="myapps-root-url-confirm-title"
                aria-describedby={showRootImpact ? 'myapps-root-url-target myapps-root-url-impact' : 'myapps-root-url-target'}
                sx={{
                    zIndex: 1510,
                    '& .MuiDialog-container': {
                        alignItems: 'flex-start',
                        justifyContent: 'center',
                        pt: 3,
                        pb: { xs: 1.5, md: 2.5 },
                    },
                }}
                paperSx={{
                    maxWidth: '560px',
                    borderRadius: 0,
                    backgroundColor: palette.dialogBg,
                    color: palette.text,
                    border: `1px solid ${palette.borderStrong}`,
                    boxShadow: isDarkMode ? '0 24px 64px rgba(2,6,23,0.56)' : '0 16px 40px rgba(15,23,42,0.16)',
                }}
            >
                <Box sx={{ px: 2.25, py: 1.5, borderBottom: `1px solid ${palette.divider}`, backgroundColor: palette.panelSoft }}>
                    <Typography id="myapps-root-url-confirm-title" component="h2" sx={{ fontSize: 16, fontWeight: 700, color: palette.text }}>
                        {t('myAppsDetailPage.accessPanel.setAsRootUrl')}
                    </Typography>
                </Box>
                <Box sx={{ px: 2.25, py: 2, display: 'grid', gap: 1.25, borderBottom: `1px solid ${palette.divider}` }}>
                    <Typography id="myapps-root-url-target" sx={{ fontSize: 14, lineHeight: 1.65, color: palette.text, overflowWrap: 'anywhere' }}>
                        {t('myAppsDetailPage.accessPanel.rootUrlConfirmDescription', { domain: pendingRootDomain })}
                    </Typography>
                    {showRootImpact && <Box id="myapps-root-url-impact" sx={accessDialogHintSx}>
                        <Box sx={{ display: 'flex', flexShrink: 0, mt: '2px', color: palette.warning }}><Info size={15} aria-hidden="true" /></Box>
                        <Typography sx={accessDialogHintTextSx}>{t('myAppsDetailPage.accessPanel.rootUrlRedeployHint')}</Typography>
                    </Box>}
                    {rootUrlDialogError && <Alert severity="error" sx={{ borderRadius: 0, overflowWrap: 'anywhere' }}>{rootUrlDialogError}</Alert>}
                </Box>
                <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, px: 2.25, py: 1.25 }}>
                    <Button autoFocus disabled={isRootUrlSubmitting} onClick={() => {
                        setPendingRootDomain(null)
                        setRootUrlDialogError(null)
                    }} sx={{
                        minWidth: 68, borderRadius: 0, boxShadow: 'none',
                        border: `1px solid ${palette.borderStrong}`,
                        backgroundColor: palette.actionBg, color: palette.subtleText,
                        '&:hover': { backgroundColor: palette.actionHover, color: palette.text, boxShadow: 'none' },
                    }}>{t('myAppsDetailPage.accessPanel.cancel')}</Button>
                    <Button
                        variant="contained"
                        disabled={!pendingRootDomain || isRootUrlSubmitting}
                        onClick={() => {
                            if (!pendingRootDomain) return
                            void handleRootUrlSelect(pendingRootDomain)
                        }}
                        sx={{
                            minWidth: 68, borderRadius: 0, boxShadow: 'none',
                            backgroundColor: '#ffbc00', border: '1px solid #ffbc00', color: '#313a46',
                            '&:hover': { backgroundColor: '#e0a700', border: '1px solid #e0a700', boxShadow: 'none' },
                        }}
                    >{isRootUrlSubmitting
                        ? <><CircularProgress color="inherit" size={16} sx={{ mr: 0.75 }} />{t('myAppsDetailPage.accessPanel.processing')}</>
                        : t('myAppsDetailPage.accessPanel.confirmRootUrlAction')}</Button>
                </Box>
            </SurfaceDialog>

            <Portal>
                <SurfaceFeedbackToast
                    autoHideDuration={3000}
                    onClose={(_, reason) => { if (reason !== 'clickaway') setFeedback(null) }}
                    open={Boolean(feedback)}
                    message={feedback?.message ?? ''}
                    severity={feedback?.severity ?? 'success'}
                    darkMode={isDarkMode}
                    zIndex={1520}
                />
            </Portal>
        </div>
    )
}
