import {
    Avatar,
    Box,
    Button,
    List,
    ListItemButton,
    Menu,
    Paper,
    Popper,
    SvgIcon,
    Typography,
} from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'

import { useAppColorMode } from '../providers/color-mode'
import { useProductAuth } from '../../features/product-auth/product-auth-provider'
import { SurfaceFeedbackToast } from '../../shared/design-system/standard-surfaces'
import { normalizeSupportedLocale } from '../../shared/i18n/i18n'
import { useIdleTimeout } from '../../shared/hooks/useIdleTimeout'
import {
    fetchUpgradeStatus,
    getUpgradeStatusRefetchInterval,
    takeCompletedUpgradeNotice,
    UPGRADE_STATUS_QUERY_KEY,
    UPGRADE_SECTION_HASH,
} from '../../shared/upgrade-status'
import { AiAssistantDrawer } from '../../features/ai/ai-assistant-drawer'
import { AiPageContextOverrideContext, captureAiPageContext, type AiPageContext } from '../../features/ai/ai-page-context'
import { PersistentIntegrationWorkspaces } from '../../features/integrations/integration-workspace-page'
import { useIntegrationSessionPrewarm } from '../../features/integrations/integration-session-bootstrap'
import { getRememberedMyAppsDetailRoute, rememberMyAppsDetailRoute } from '../../features/my-apps/my-app-detail-overlay-intent'
import { shellNavigationItems } from './shell-navigation'
import './app-shell.css'

type AppNavIconSegment =
    | (typeof shellNavigationItems)[number]['segment']
    | 'appstore'
    | 'custom-install'
    | 'ai-deploy'
    | 'ai-agents'
    | 'ai-skills'
    | 'ai-models'

type ApplicationSubNavigationItem = {
    key: string
    label: string
    to: string
    active: boolean
    icon: AppNavIconSegment
}

type PlatformBrandState = {
    title: string
    logoUrl: string
    copyrightText: string
}

const navigationSections = [
    {
        key: 'system',
        // AI 助手菜单暂缓上线，后续阶段恢复 'ai' 入口
        segments: ['dashboard', 'applications', 'databases', 'cronjob', 'containers', 'gateway', 'repository'],
    },
    {
        key: 'tools',
        segments: ['terminal', 'services', 'logs', 'users', 'settings'],
    },
] as const

const LAST_APPLICATIONS_ROUTE_KEY = 'websoft9:last-applications-route'
const SHELL_NAV_COLLAPSED_STORAGE_KEY = 'websoft9:shell-nav-collapsed'
const DEFAULT_PLATFORM_BRAND_LOGO_URL = '/websoft9.png'

function isValidPlatformBrandLogoUrl(value: string) {
    const trimmed = value.trim()
    if (!trimmed) {
        return false
    }
    if (trimmed.startsWith('/')) {
        return true
    }
    return /^https?:\/\//i.test(trimmed)
}

function ShellNavIcon({ segment }: { segment: AppNavIconSegment }) {
    switch (segment) {
        case 'dashboard':
            return <SvgIcon viewBox="0 0 24 24"><path d="M4 4h7v7H4V4Zm9 0h7v5h-7V4ZM4 13h7v7H4v-7Zm9-2h7v9h-7v-9Z" /></SvgIcon>
        case 'applications':
            return <SvgIcon viewBox="0 0 24 24"><path d="M4 5h7v6H4V5Zm9 0h7v6h-7V5ZM4 13h7v6H4v-6Zm9 0h7v6h-7v-6Zm-7-6v2h3V7H6Zm9 0v2h3V7h-3Zm-9 8v2h3v-2H6Zm9 0v2h3v-2h-3Z" /></SvgIcon>
        case 'appstore':
            return <SvgIcon viewBox="0 0 24 24"><path d="M6.2 4h11.6l1.35 4.6h1.1v1.8H19V18a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7.6H3.75V8.6h1.1L6.2 4Zm1.35 1.8-.82 2.8h10.54l-.82-2.8H7.55ZM6.8 10.4V18a.2.2 0 0 0 .2.2h10a.2.2 0 0 0 .2-.2v-7.6H6.8Zm2.2 2.2h6v1.8H9v-1.8Z" /></SvgIcon>
        case 'myapps':
            return <SvgIcon viewBox="0 0 24 24"><path d="M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm0 4v10h12V8H6Zm2 2h4v4H8v-4Z" /></SvgIcon>
        case 'ai':
            return <SvgIcon viewBox="0 0 24 24"><path d="M12 2 14.2 8.1 20 10l-5.8 1.9L12 18l-2.2-6.1L4 10l5.8-1.9L12 2Zm6.5 12 1.1 3 3 1.1-3 1.1-1.1 3-1.1-3-3-1.1 3-1.1 1.1-3Z" /></SvgIcon>
        case 'ai-deploy':
            return <SvgIcon viewBox="0 0 24 24"><path d="M12 2 4 9h4v9h8v-9h4L12 2Zm-2 9h4v5h-4v-5Z" /></SvgIcon>
        case 'ai-agents':
            return <SvgIcon viewBox="0 0 24 24"><path d="M11 7V6a2 2 0 1 1 2 0h-2Zm-5 4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-7Zm2 0v7h8v-7H8Zm1 2h2v2H9v-2Zm4 0h2v2h-2v-2Z" /></SvgIcon>
        case 'ai-skills':
            return <SvgIcon viewBox="0 0 24 24"><path d="m12 2 1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2Zm-5 11 4 9H3l4-9Zm6 0 4 9h-8l4-9Z" /></SvgIcon>
        case 'ai-models':
            return <SvgIcon viewBox="0 0 24 24"><path d="M9 3h6v2h2a2 2 0 0 1 2 2v2h2v6h-2v2a2 2 0 0 1-2 2h-2v2H9v-2H7a2 2 0 0 1-2-2v-2H3V9h2V7a2 2 0 0 1 2-2h2V3Zm0 4H7v10h2v2h6v-2h2V7h-2V5H9v2Zm1 3h4v4h-4v-4Z" /></SvgIcon>
        case 'custom-install':
            return <SvgIcon viewBox="0 0 24 24"><path d="M4 6.5A2.5 2.5 0 0 1 6.5 4H11v2H6.5a.5.5 0 0 0-.5.5V11H4V6.5Zm9-2.5h4.5A2.5 2.5 0 0 1 20 6.5V11h-2V6.5a.5.5 0 0 0-.5-.5H13V4ZM4 13h2v4.5a.5.5 0 0 0 .5.5H11v2H6.5A2.5 2.5 0 0 1 4 17.5V13Zm14 0h2v4.5a2.5 2.5 0 0 1-2.5 2.5H13v-2h4.5a.5.5 0 0 0 .5-.5V13Zm-7-4 5 3-5 3V9Z" /></SvgIcon>
        case 'databases':
            return <SvgIcon viewBox="0 0 24 24"><path d="M12 3C7.58 3 4 4.79 4 7v10c0 2.21 3.58 4 8 4s8-1.79 8-4V7c0-2.21-3.58-4-8-4Zm0 2c3.87 0 6 1.5 6 2s-2.13 2-6 2-6-1.5-6-2 2.13-2 6-2ZM6 17v-2.58c1.3.98 3.32 1.58 6 1.58s4.7-.6 6-1.58V17c0 .5-2.13 2-6 2s-6-1.5-6-2Zm0-5v-2.58c1.3.98 3.32 1.58 6 1.58s4.7-.6 6-1.58V12c0 .5-2.13 2-6 2s-6-1.5-6-2Z" /></SvgIcon>
        case 'containers':
            return <SvgIcon viewBox="0 0 24 24"><path d="M3 7.5 12 3l9 4.5V16l-9 5-9-5V7.5Zm2 1.24V14.8l6 3.33V12L5 8.74Zm14 0L13 12v6.13l6-3.33V8.74ZM12 10.26l6.02-3.01L12 4.24 5.98 7.25 12 10.26Z" /></SvgIcon>
        case 'gateway':
            return <SvgIcon viewBox="0 0 24 24"><path d="M12 3 4 7v5c0 4.97 3.44 9.62 8 10.8 4.56-1.18 8-5.83 8-10.8V7l-8-4Zm0 2.18 6 3v3.64c0 3.86-2.52 7.57-6 8.73-3.48-1.16-6-4.87-6-8.73V8.18l6-3ZM8 11h8v2H8v-2Z" /></SvgIcon>
        case 'repository':
            return <SvgIcon viewBox="0 0 24 24"><path d="M5 4h9a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H5V4Zm2 2v12h7a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1H7Zm11 1h2v10h-2V7Z" /></SvgIcon>
        case 'terminal':
            return <SvgIcon viewBox="0 0 24 24"><path d="M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm0 2v10h16V7H4Zm3 2 4 3-4 3v-2l1.5-1L7 11V9Zm6 4h4v2h-4v-2Z" /></SvgIcon>
        case 'cronjob':
            return <SvgIcon viewBox="0 0 24 24"><path d="M6 3h2v2h8V3h2v2h2a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h2V3Zm14 7H4v10h16V10Zm-3 3v5h-5v-5h5Zm-7 0v2H7v-2h3Zm0 3v2H7v-2h3Z" /></SvgIcon>
        case 'services':
            return <SvgIcon viewBox="0 0 24 24"><path d="M13.73 3 15 5.55l2.82.41-2.04 1.99.48 2.81L13.73 9.4 11.2 10.76l.48-2.81-2.04-1.99 2.82-.41L13.73 3ZM6 13h5v2H6v-2Zm0 4h12v2H6v-2Zm7-4h5v2h-5v-2Z" /></SvgIcon>
        case 'logs':
            return <SvgIcon viewBox="0 0 24 24"><path d="M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm1 4v2h10V8H7Zm0 4v2h10v-2H7Zm0 4v2h7v-2H7Z" /></SvgIcon>
        case 'users':
            return <SvgIcon viewBox="0 0 24 24"><path d="M12 12a4 4 0 1 0-4-4 4 4 0 0 0 4 4Zm0 2c-3.33 0-6 1.79-6 4v1h12v-1c0-2.21-2.67-4-6-4Zm7-4a3 3 0 1 0-2.99-3A3 3 0 0 0 19 10Zm0 5c-.71 0-1.38.08-2 .22A5.55 5.55 0 0 1 20 19v1h2v-1c0-2.21-1.79-4-4-4Z" /></SvgIcon>
        case 'settings':
            return <SvgIcon viewBox="0 0 24 24"><path d="m19.14 12.94.04-.94-.04-.94 2.03-1.58-1.92-3.32-2.39.97a7.4 7.4 0 0 0-1.63-.94L14.96 2h-3.92l-.27 2.19c-.58.22-1.13.53-1.63.94l-2.39-.97-1.92 3.32 2.03 1.58-.04.94.04.94-2.03 1.58 1.92 3.32 2.39-.97c.5.41 1.05.72 1.63.94l.27 2.19h3.92l.27-2.19c.58-.22 1.13-.53 1.63-.94l2.39.97 1.92-3.32-2.03-1.58ZM13 15.5A3.5 3.5 0 1 1 13 8.5a3.5 3.5 0 0 1 0 7Z" /></SvgIcon>
        default:
            return <SvgIcon viewBox="0 0 24 24"><path d="M5 5h14v14H5z" /></SvgIcon>
    }
}

function SidebarCollapseIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M20 3H4C2.9 3 2 3.9 2 5v14c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 2v14H9V5h11zM4 5h3v14H4V5z" /></SvgIcon>
}

function SidebarExpandIcon() {
    // panel-right: left main area + right strip (mirrored panel-left)
    return <SvgIcon viewBox="0 0 24 24"><path d="M20 3H4C2.9 3 2 3.9 2 5v14c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM4 5h11v14H4V5zm13 0h3v14h-3V5z" /></SvgIcon>
}

function ExpandMoreIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="m7 10 5 5 5-5H7Z" /></SvgIcon>
}

function ChevronSmallRightIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="m10 7 5 5-5 5V7Z" /></SvgIcon>
}

function SunIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M6.76 4.84 5.35 3.43 3.93 4.85l1.41 1.41 1.42-1.42ZM1 13h3v-2H1v2Zm10 10h2v-3h-2v3Zm9.07-18.15-1.41-1.42-1.42 1.42 1.41 1.41 1.42-1.41ZM17.66 18.36l1.41 1.41 1.42-1.41-1.42-1.42-1.41 1.42ZM20 13h3v-2h-3v2ZM11 1v3h2V1h-2Zm6 11a5 5 0 1 1-5-5 5 5 0 0 1 5 5ZM4.93 19.07l1.41-1.41-1.42-1.42-1.41 1.42 1.42 1.41Z" /></SvgIcon>
}

function MoonIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 0 1 11.21 3c0-.34.02-.67.05-1A1 1 0 0 0 10 1 10 10 0 1 0 22 13a1 1 0 0 0-1-1 8.36 8.36 0 0 1 0 .79Z" /></SvgIcon>
}

function PersonIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M12 12a4.25 4.25 0 1 0-4.25-4.25A4.26 4.26 0 0 0 12 12Zm0 2.13c-3.45 0-6.25 2.19-6.25 4.87V21h12.5v-2c0-2.68-2.8-4.87-6.25-4.87Z" /></SvgIcon>
}

function GlobeIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20A10 10 0 0 0 12 2Zm0 2c.55 0 1.33.6 2.04 2H9.96C10.67 4.6 11.45 4 12 4Zm-2.5.44A9.08 9.08 0 0 0 7.33 8H4.61A8.03 8.03 0 0 1 9.5 4.44ZM4.06 10h3.22a15.28 15.28 0 0 0-.2 2c0 .68.07 1.35.2 2H4.06A8.07 8.07 0 0 1 4 12c0-.7.02-1.38.06-2Zm.55 6h2.72A9.08 9.08 0 0 0 9.5 19.56 8.03 8.03 0 0 1 4.61 16Zm5.35 3.56C10.67 21.4 11.45 22 12 22c.55 0 1.33-.6 2.04-2H9.96v-.44Zm4.54-3.56a9.08 9.08 0 0 0 2.17-3.56h2.72A8.03 8.03 0 0 1 14.5 19.56ZM19.94 14h-3.22c.13-.65.2-1.32.2-2s-.07-1.35-.2-2h3.22c.04.62.06 1.3.06 2s-.02 1.38-.06 2Zm-.55-6h-2.72A9.08 9.08 0 0 0 14.5 4.44 8.03 8.03 0 0 1 19.39 8ZM9.96 8c.44-1.56 1.16-2.66 1.85-2.94A4.5 4.5 0 0 1 12 5c.06 0 .13 0 .19.06C12.88 5.34 13.6 6.44 14.04 8H9.96Zm-.68 2h5.44c.14.63.21 1.3.21 2s-.07 1.37-.21 2H9.28A12.9 12.9 0 0 1 9.07 12c0-.7.07-1.37.21-2Z" /></SvgIcon>
}

function ZhCNIcon() {
    return (
        <Box component="span" sx={{ fontSize: '1.25em', lineHeight: 1, display: 'inline-flex', alignItems: 'center' }}>🇨🇳</Box>
    )
}

function EnIcon() {
    return (
        <Box component="span" sx={{ fontSize: '1.25em', lineHeight: 1, display: 'inline-flex', alignItems: 'center' }}>🇬🇧</Box>
    )
}

function UpdateIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm0 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm-1 11V8.8L9.4 10.4 8 9l4-4 4 4-1.4 1.4L13 8.8V15h-2Z" /></SvgIcon>
}

function MenuIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M4 7h16v2H4V7Zm0 4h16v2H4v-2Zm0 4h16v2H4v-2Z" /></SvgIcon>
}

function LogoutIcon() {
    return <SvgIcon viewBox="0 0 24 24"><path d="M10 17v-3H3v-4h7V7l5 5-5 5Zm8 2h-6v-2h6V7h-6V5h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2Z" /></SvgIcon>
}

function AppShellRouteFallback() {
    return (
        <Box sx={{ minHeight: 'calc(100vh - 180px)', px: 2 }} aria-hidden="true">
            <Box
                sx={{
                    height: 1,
                    width: '100%',
                    borderRadius: 2,
                    backgroundColor: 'transparent',
                }}
            />
        </Box>
    )
}

export function AppShell() {
    const { t, i18n } = useTranslation('shell')
    const navigate = useNavigate()
    const location = useLocation()
    const queryClient = useQueryClient()
    const { isSubmitting, logout, refresh, status } = useProductAuth()
    const [userMenuAnchor, setUserMenuAnchor] = useState<HTMLElement | null>(null)
    const [localeMenuAnchor, setLocaleMenuAnchor] = useState<HTMLElement | null>(null)
    const [appearanceMenuAnchor, setAppearanceMenuAnchor] = useState<HTMLElement | null>(null)
    const [upgradeMenuAnchor, setUpgradeMenuAnchor] = useState<HTMLElement | null>(null)
    // Set when the previous page was reloaded right after a finished upgrade, so the operator
    // gets one global confirmation on whatever page they land on.
    const [completedUpgradeVersion, setCompletedUpgradeVersion] = useState<string | null>(null)

    useEffect(() => {
        const version = takeCompletedUpgradeNotice()
        if (version) {
            setCompletedUpgradeVersion(version)
            // The version we just installed is the latest one, so drop the cached "update
            // available" answer instead of waiting for it to go stale.
            void queryClient.invalidateQueries({ queryKey: UPGRADE_STATUS_QUERY_KEY })
        }
    }, [queryClient])

    const { data: upgradeStatus } = useQuery({
        queryKey: UPGRADE_STATUS_QUERY_KEY,
        queryFn: fetchUpgradeStatus,
        // Pending background downloads are reflected in both the shell notice and settings.
        staleTime: 5 * 60_000,
        retry: false,
        enabled: Boolean(status?.enabled && status?.authenticated),
        refetchInterval: (query) => getUpgradeStatusRefetchInterval(query.state.data),
    })

    // This stays visible until the upgrade actually happens. Hiding it on "Later" left the
    // operator with no hint at all that a newer release was waiting.
    const upgradeNotice = useMemo(() => {
        if (!upgradeStatus?.upgrade_available) {
            return null
        }

        return {
            version: upgradeStatus.latest_version || upgradeStatus.target_version || '',
            readyToInstall: upgradeStatus.state === 'ready',
            currentVersion: upgradeStatus.current_version,
        }
    }, [upgradeStatus])

    function handleGoToUpgrade() {
        setUpgradeMenuAnchor(null)
        navigate(`/settings${UPGRADE_SECTION_HASH}`)
    }
    const [collapsedApplicationsAnchor, setCollapsedApplicationsAnchor] = useState<HTMLElement | null>(null)
    const collapsedApplicationsCloseTimerRef = useRef<number | null>(null)
    const [collapsedAiAnchor, setCollapsedAiAnchor] = useState<HTMLElement | null>(null)
    const collapsedAiCloseTimerRef = useRef<number | null>(null)
    const { colorMode, setColorMode } = useAppColorMode()
    const [navCollapsed, setNavCollapsed] = useState<boolean>(() => {
        if (typeof window === 'undefined') {
            return false
        }

        return window.localStorage.getItem(SHELL_NAV_COLLAPSED_STORAGE_KEY) === 'true'
    })
    const [applicationsExpanded, setApplicationsExpanded] = useState(true)
    const [aiExpanded, setAiExpanded] = useState(true)
    const [mobileNavOpen, setMobileNavOpen] = useState(false)
    const [aiDrawerOpen, setAiDrawerOpen] = useState(false)
    const [aiDrawerPageContext, setAiDrawerPageContext] = useState<AiPageContext | null>(null)
    const [aiDrawerInitialInput, setAiDrawerInitialInput] = useState<string | null>(null)
    const [aiPageContextOverride, setAiPageContextOverride] = useState<AiPageContext | null>(null)
    const [isMobileViewport, setIsMobileViewport] = useState(false)
    const [platformBrand, setPlatformBrand] = useState<PlatformBrandState>({
        title: t('brand.title'),
        logoUrl: DEFAULT_PLATFORM_BRAND_LOGO_URL,
        copyrightText: t('footer.copyright'),
    })
    const [brandLogoSrc, setBrandLogoSrc] = useState(DEFAULT_PLATFORM_BRAND_LOGO_URL)

    const resolvedLocale = i18n.resolvedLanguage ?? 'en'
    const activeIntegrationRoute = /^\/(containers|gateway|repository)$/.test(location.pathname)
    const terminalRoute = location.pathname === '/terminal'
    const aiAgentsRoute = location.pathname === '/ai/agents'
    const isAiContext = /^\/ai(\/|$)/.test(location.pathname)
    const useWhiteWorkspaceSurface =
        location.pathname.startsWith('/ai') ||
        location.pathname === '/applications' ||
        location.pathname.startsWith('/applications/') ||
        location.pathname === '/appstore' ||
        location.pathname === '/myapps' ||
        location.pathname.startsWith('/myapps/') ||
        location.pathname === '/dashboard' ||
        location.pathname === '/terminal' ||
        location.pathname === '/cronjob' ||
        location.pathname === '/services' ||
        location.pathname === '/databases' ||
        location.pathname === '/logs' ||
        location.pathname === '/users' ||
        location.pathname === '/settings'
    const isChineseLocale = resolvedLocale === 'zh-CN'
    const currentUserLabel = status?.current_user?.username || status?.current_user?.display_name || t('user.menu.profile')
    const normalizedLocale = normalizeSupportedLocale(resolvedLocale)
    const isNavCollapsed = navCollapsed && !isMobileViewport
    const footerLinks = useMemo(
        () => [
            {
                key: 'website',
                href: isChineseLocale ? 'https://websoft9.com/' : 'https://websoft9.com/en-US/',
                label: t('footer.website'),
            },
            {
                key: 'github',
                href: 'https://github.com/Websoft9/',
                label: t('footer.github'),
            },
            {
                key: 'manual',
                href: isChineseLocale ? 'https://support.websoft9.com/' : 'https://support.websoft9.com/en/',
                label: t('footer.manual'),
            },
            {
                key: 'ticket',
                href: isChineseLocale ? 'https://support.websoft9.com/docs/helpdesk/#contact' : 'https://support.websoft9.com/en/docs/helpdesk#contact',
                label: t('footer.ticket'),
            },
        ],
        [isChineseLocale, t],
    )

    useIntegrationSessionPrewarm()

    useEffect(() => {
        let disposed = false

        async function loadPlatformBrand() {
            try {
                const response = await fetch('/api/settings/platform_brand', {
                    credentials: 'include',
                    headers: {
                        Accept: 'application/json',
                    },
                })

                if (!response.ok) {
                    return
                }

                const payload = (await response.json()) as { title?: unknown; logo_url?: unknown; copyright_text?: unknown }
                if (disposed) {
                    return
                }

                const resolvedTitle = typeof payload.title === 'string' && payload.title.trim() ? payload.title.trim() : t('brand.title')
                const resolvedLogoUrlRaw = typeof payload.logo_url === 'string' ? payload.logo_url.trim() : ''
                const resolvedLogoUrl = isValidPlatformBrandLogoUrl(resolvedLogoUrlRaw) ? resolvedLogoUrlRaw : DEFAULT_PLATFORM_BRAND_LOGO_URL
                const resolvedCopyrightText = typeof payload.copyright_text === 'string' && payload.copyright_text.trim() ? payload.copyright_text.trim() : t('footer.copyright')

                setPlatformBrand({
                    title: resolvedTitle,
                    logoUrl: resolvedLogoUrl,
                    copyrightText: resolvedCopyrightText,
                })
                setBrandLogoSrc(resolvedLogoUrl)
                document.title = resolvedTitle
            } catch {
                if (!disposed) {
                    setPlatformBrand({
                        title: t('brand.title'),
                        logoUrl: DEFAULT_PLATFORM_BRAND_LOGO_URL,
                        copyrightText: t('footer.copyright'),
                    })
                    setBrandLogoSrc(DEFAULT_PLATFORM_BRAND_LOGO_URL)
                }
            }
        }

        void loadPlatformBrand()

        return () => {
            disposed = true
        }
    }, [t])

    useEffect(() => {
        function handlePlatformBrandUpdate(event: Event) {
            const customEvent = event as CustomEvent<{ key?: string; value?: string }>
            const key = customEvent.detail?.key
            const value = customEvent.detail?.value
            if (typeof key !== 'string' || typeof value !== 'string') {
                return
            }

            if (key === 'title') {
                const nextTitle = value.trim() || t('brand.title')
                setPlatformBrand((current) => ({
                    ...current,
                    title: nextTitle,
                }))
                document.title = nextTitle
                return
            }

            if (key === 'logo_url') {
                const nextLogoUrl = isValidPlatformBrandLogoUrl(value) ? value.trim() : DEFAULT_PLATFORM_BRAND_LOGO_URL
                setPlatformBrand((current) => ({
                    ...current,
                    logoUrl: nextLogoUrl,
                }))
                setBrandLogoSrc(nextLogoUrl)
                return
            }

            if (key === 'favicon_url') {
                const nextFavicon = value.trim() || '/favicon.ico?v=20260509c'
                const busted = nextFavicon.includes('?') ? `${nextFavicon}&_t=${Date.now()}` : `${nextFavicon}?_t=${Date.now()}`
                const faviconLink = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
                if (faviconLink) {
                    faviconLink.href = busted
                }
                const shortcutLink = document.querySelector<HTMLLinkElement>('link[rel="shortcut icon"]')
                if (shortcutLink) {
                    shortcutLink.href = busted
                }
            }

            if (key === 'copyright_text') {
                setPlatformBrand((current) => ({
                    ...current,
                    copyrightText: value.trim() || t('footer.copyright'),
                }))
            }
        }

        window.addEventListener('websoft9:platform-brand-updated', handlePlatformBrandUpdate as EventListener)
        return () => {
            window.removeEventListener('websoft9:platform-brand-updated', handlePlatformBrandUpdate as EventListener)
        }
    }, [t])

    useEffect(() => {
        if (typeof window === 'undefined') {
            return
        }

        window.localStorage.setItem(SHELL_NAV_COLLAPSED_STORAGE_KEY, String(navCollapsed))
    }, [navCollapsed])

    useEffect(() => {
        const pathWithSearch = `${location.pathname}${location.search}`

        if (/^\/myapps\/[^/]+/.test(location.pathname)) {
            rememberMyAppsDetailRoute(pathWithSearch)
            return
        }

        if (location.pathname === '/myapps') {
            rememberMyAppsDetailRoute(null)
        }
    }, [location.pathname, location.search])

    useEffect(() => {
        if (typeof window === 'undefined') {
            return
        }

        const pathWithSearch = `${location.pathname}${location.search}`

        if (location.pathname === '/applications/deploy' || location.pathname === '/applications/custom-install') {
            window.sessionStorage.setItem(LAST_APPLICATIONS_ROUTE_KEY, pathWithSearch)
        }
    }, [location.pathname, location.search])

    const rememberedMyAppDetailRoute = useMemo(() => {
        return getRememberedMyAppsDetailRoute()
    }, [location.pathname, location.search])
    const myAppsNavigationTarget = rememberedMyAppDetailRoute && !location.pathname.startsWith('/myapps')
        ? rememberedMyAppDetailRoute
        : '/myapps'
    const rememberedApplicationsRoute = useMemo(() => {
        if (typeof window === 'undefined') {
            return null
        }

        return window.sessionStorage.getItem(LAST_APPLICATIONS_ROUTE_KEY)
    }, [location.pathname, location.search])
    const applicationsNavigationTarget = rememberedApplicationsRoute && !location.pathname.startsWith('/applications')
        ? rememberedApplicationsRoute
        : '/applications/deploy'
    const isApplicationsContext = /^\/(applications|appstore|myapps)(\/|$)/.test(location.pathname)
    const applicationSubNavigation = useMemo<ApplicationSubNavigationItem[]>(
        () => [
            {
                key: 'myapps',
                label: t('nav.myApps.label'),
                to: '/myapps',
                active: location.pathname === '/myapps' || location.pathname.startsWith('/myapps/'),
                icon: 'myapps',
            },
            {
                key: 'appstore',
                label: t('nav.appStore.label'),
                to: '/appstore',
                active: location.pathname === '/appstore',
                icon: 'appstore',
            },
            {
                key: 'deploy',
                label: t('applicationsHubPage.menu.action'),
                to: applicationsNavigationTarget,
                active: location.pathname === '/applications/deploy' || location.pathname === '/applications/custom-install',
                icon: 'custom-install',
            },
        ],
        [applicationsNavigationTarget, location.pathname, t],
    )

    useEffect(() => {
        if (isApplicationsContext) {
            setApplicationsExpanded(true)
        }
    }, [isApplicationsContext])

    const aiSubNavigation = useMemo<ApplicationSubNavigationItem[]>(
        () => [
            {
                key: 'ai-deploy',
                label: t('nav.aiDeploy.label'),
                to: '/ai/deploy',
                active: location.pathname === '/ai/deploy',
                icon: 'ai-deploy',
            },
            {
                key: 'ai-agents',
                label: t('nav.aiAgents.label'),
                to: '/ai/agents',
                active: location.pathname === '/ai/agents',
                icon: 'ai-agents',
            },
            {
                key: 'ai-skills',
                label: t('nav.aiSkills.label'),
                to: '/ai/skills',
                active: location.pathname === '/ai/skills',
                icon: 'ai-skills',
            },
            {
                key: 'ai-models',
                label: t('nav.aiModels.label'),
                to: '/ai/models',
                active: location.pathname === '/ai/models',
                icon: 'ai-models',
            },
        ],
        [location.pathname, t],
    )

    useEffect(() => {
        if (isAiContext) {
            setAiExpanded(true)
        }
    }, [isAiContext])

    useEffect(() => {
        if (typeof window === 'undefined') {
            return undefined
        }

        const mediaQuery = window.matchMedia('(max-width: 767px)')
        const handleChange = (event: MediaQueryListEvent | MediaQueryList) => {
            setIsMobileViewport(event.matches)
        }

        handleChange(mediaQuery)

        const listener = (event: MediaQueryListEvent) => {
            handleChange(event)
        }

        mediaQuery.addEventListener('change', listener)

        return () => {
            mediaQuery.removeEventListener('change', listener)
        }
    }, [])

    useEffect(() => {
        if (!isNavCollapsed && collapsedApplicationsAnchor) {
            setCollapsedApplicationsAnchor(null)
        }
    }, [collapsedApplicationsAnchor, isNavCollapsed])

    useEffect(() => {
        if (!isNavCollapsed && collapsedAiAnchor) {
            setCollapsedAiAnchor(null)
        }
    }, [collapsedAiAnchor, isNavCollapsed])

    useEffect(() => {
        setCollapsedApplicationsAnchor(null)
        setCollapsedAiAnchor(null)
        setLocaleMenuAnchor(null)
        setAppearanceMenuAnchor(null)
        setMobileNavOpen(false)
        setAiDrawerOpen(false)
        setAiDrawerInitialInput(null)
    }, [location.pathname])

    useEffect(() => {
        return () => {
            if (collapsedApplicationsCloseTimerRef.current) {
                window.clearTimeout(collapsedApplicationsCloseTimerRef.current)
            }
            if (collapsedAiCloseTimerRef.current) {
                window.clearTimeout(collapsedAiCloseTimerRef.current)
            }
        }
    }, [])

    useEffect(() => {
        const handleOpenAssistant = (event: Event) => {
            const detail = (event as CustomEvent<{ prompt?: string; pageContext?: AiPageContext }>).detail
            setAiDrawerInitialInput(typeof detail?.prompt === 'string' && detail.prompt.trim() ? detail.prompt : null)
            setAiDrawerPageContext(
                detail?.pageContext ?? aiPageContextOverride ?? captureAiPageContext(location.pathname, location.search),
            )
            setAiDrawerOpen(true)
        }
        window.addEventListener('websoft9:open-ai-assistant', handleOpenAssistant as EventListener)
        return () => {
            window.removeEventListener('websoft9:open-ai-assistant', handleOpenAssistant as EventListener)
        }
    }, [aiPageContextOverride, location.pathname, location.search])

    function openCollapsedAiMenu(anchor: HTMLElement) {
        if (collapsedAiCloseTimerRef.current) {
            window.clearTimeout(collapsedAiCloseTimerRef.current)
            collapsedAiCloseTimerRef.current = null
        }
        setCollapsedAiAnchor(anchor)
    }

    function closeCollapsedAiMenuWithDelay() {
        if (collapsedAiCloseTimerRef.current) {
            window.clearTimeout(collapsedAiCloseTimerRef.current)
        }
        collapsedAiCloseTimerRef.current = window.setTimeout(() => {
            setCollapsedAiAnchor(null)
            collapsedAiCloseTimerRef.current = null
        }, 220)
    }

    function openCollapsedApplicationsMenu(anchor: HTMLElement) {
        if (collapsedApplicationsCloseTimerRef.current) {
            window.clearTimeout(collapsedApplicationsCloseTimerRef.current)
            collapsedApplicationsCloseTimerRef.current = null
        }

        setCollapsedApplicationsAnchor(anchor)
    }

    function closeCollapsedApplicationsMenuWithDelay() {
        if (collapsedApplicationsCloseTimerRef.current) {
            window.clearTimeout(collapsedApplicationsCloseTimerRef.current)
        }

        collapsedApplicationsCloseTimerRef.current = window.setTimeout(() => {
            setCollapsedApplicationsAnchor(null)
            collapsedApplicationsCloseTimerRef.current = null
        }, 220)
    }

    async function persistCurrentUserLocale(locale: string) {
        const currentUser = status?.current_user
        if (!status?.enabled || !status.authenticated || !currentUser) {
            return
        }

        await fetch(`/api/auth/users/${encodeURIComponent(currentUser.id)}`, {
            method: 'PUT',
            credentials: 'include',
            headers: {
                Accept: 'application/json',
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                display_name: currentUser.display_name,
                locale,
            }),
        })

        await refresh()
    }

    function handleSelectColorMode(nextMode: 'light' | 'dark') {
        setAppearanceMenuAnchor(null)
        setColorMode(nextMode)
    }

    function handleSelectLocale(nextLocale: 'en' | 'zh-CN') {
        const nextNormalizedLocale = normalizeSupportedLocale(nextLocale)
        setLocaleMenuAnchor(null)
        void i18n.changeLanguage(nextNormalizedLocale)
        void persistCurrentUserLocale(nextNormalizedLocale)
    }

    // Idle timeout: auto-logout after 30 minutes of inactivity
    const isAuthenticated = status?.enabled && status?.authenticated
    useIdleTimeout(
        () => {
            if (!isAuthenticated || isSubmitting) {
                return
            }

            void logout().then(() => {
                navigate('/auth/login', { replace: true })
            })
        },
        { enabled: isAuthenticated },
    )

    return (
        <AiPageContextOverrideContext.Provider value={setAiPageContextOverride}>
            <Box className={`app-shell-root app-shell-root--${colorMode} ${isNavCollapsed ? 'app-shell-root--collapsed' : ''} ${mobileNavOpen ? 'app-shell-root--mobile-nav-open' : ''}`}>
                <Box className="app-shell-frame">
                    <Box className="app-shell-mobile-backdrop" onClick={() => setMobileNavOpen(false)} />
                    <Box component="aside" className="app-shell-sidebar">
                        <Box className="app-shell-sidebar-inner">
                            <Box className="app-shell-sidebar-header">
                                <Box className="app-shell-brand">
                                    <Box
                                        component="img"
                                        alt={t('brand.logoAriaLabel')}
                                        className="app-shell-brand-mark"
                                        src={brandLogoSrc}
                                        onError={() => {
                                            setBrandLogoSrc(DEFAULT_PLATFORM_BRAND_LOGO_URL)
                                        }}
                                    />
                                    <Box className="app-shell-brand-copy">
                                        <Typography className="app-shell-brand-title">{platformBrand.title}</Typography>
                                    </Box>
                                </Box>
                            </Box>

                            <Box className="app-shell-nav-scroll">
                                {navigationSections.map((section) => (
                                    <Box key={section.key} className="app-shell-nav-section">
                                        <Typography className="app-shell-section-label">
                                            {t(`navigation.sections.${section.key}`)}
                                        </Typography>
                                        <List disablePadding>
                                            {section.segments.map((segment) => {
                                                const item = shellNavigationItems.find((entry) => entry.segment === segment)

                                                if (!item) {
                                                    return null
                                                }

                                                if (item.segment === 'applications') {
                                                    return (
                                                        <Box key={item.segment} className="app-shell-nav-group">
                                                            <ListItemButton
                                                                className={`app-shell-nav-item app-shell-nav-item--parent ${(isApplicationsContext || Boolean(collapsedApplicationsAnchor)) ? 'active' : ''}`}
                                                                component={NavLink}
                                                                to={myAppsNavigationTarget}
                                                                onMouseEnter={(event) => {
                                                                    if (isNavCollapsed) {
                                                                        openCollapsedApplicationsMenu(event.currentTarget)
                                                                    }
                                                                }}
                                                                onMouseLeave={() => {
                                                                    if (isNavCollapsed) {
                                                                        closeCollapsedApplicationsMenuWithDelay()
                                                                    }
                                                                }}
                                                                onClick={(event) => {
                                                                    if (!isNavCollapsed) {
                                                                        if (isApplicationsContext) {
                                                                            event.preventDefault()
                                                                        }
                                                                        setApplicationsExpanded((current) => !current)
                                                                    }
                                                                }}
                                                            >
                                                                <Box className="app-shell-nav-item-leading" aria-hidden="true">
                                                                    <Box className="app-shell-nav-item-icon">
                                                                        <ShellNavIcon segment={item.segment} />
                                                                    </Box>
                                                                    {isNavCollapsed ? (
                                                                        <Box className="app-shell-nav-item-collapsed-indicator">
                                                                            <ChevronSmallRightIcon />
                                                                        </Box>
                                                                    ) : null}
                                                                </Box>
                                                                <Typography className="app-shell-nav-item-label" variant="body2">
                                                                    {t(`nav.${item.pageKey}.label`)}
                                                                </Typography>
                                                                {!isNavCollapsed ? (
                                                                    <Box
                                                                        className="app-shell-nav-item-trailing"
                                                                        aria-hidden="true"
                                                                        onClick={(event) => {
                                                                            event.preventDefault()
                                                                            event.stopPropagation()
                                                                            setApplicationsExpanded((currentValue) => !currentValue)
                                                                        }}
                                                                    >
                                                                        {applicationsExpanded ? <ExpandMoreIcon /> : <ChevronSmallRightIcon />}
                                                                    </Box>
                                                                ) : null}
                                                            </ListItemButton>

                                                            {!isNavCollapsed && applicationsExpanded ? (
                                                                <Box className="app-shell-subnav">
                                                                    {applicationSubNavigation.map((subItem) => (
                                                                        <ListItemButton
                                                                            component={NavLink}
                                                                            key={subItem.key}
                                                                            className={`app-shell-nav-item app-shell-nav-item--secondary ${subItem.active ? 'active' : ''}`}
                                                                            to={subItem.key === 'myapps' ? myAppsNavigationTarget : subItem.to}
                                                                        >
                                                                            <Box className="app-shell-nav-item-icon" aria-hidden="true">
                                                                                <ShellNavIcon segment={subItem.icon} />
                                                                            </Box>
                                                                            <Typography className="app-shell-nav-item-label app-shell-nav-item-label--secondary" variant="body2">
                                                                                {subItem.label}
                                                                            </Typography>
                                                                        </ListItemButton>
                                                                    ))}
                                                                </Box>
                                                            ) : null}

                                                            {isNavCollapsed ? (
                                                                <Popper
                                                                    anchorEl={collapsedApplicationsAnchor}
                                                                    open={Boolean(collapsedApplicationsAnchor)}
                                                                    placement="right"
                                                                    sx={{ zIndex: 1400 }}
                                                                    modifiers={[
                                                                        {
                                                                            name: 'offset',
                                                                            options: {
                                                                                offset: [0, 0],
                                                                            },
                                                                        },
                                                                    ]}
                                                                >
                                                                    <Paper
                                                                        elevation={0}
                                                                        className={`app-shell-collapsed-submenu app-shell-collapsed-submenu--${colorMode}`}
                                                                        onMouseEnter={() => {
                                                                            if (collapsedApplicationsCloseTimerRef.current) {
                                                                                window.clearTimeout(collapsedApplicationsCloseTimerRef.current)
                                                                                collapsedApplicationsCloseTimerRef.current = null
                                                                            }
                                                                        }}
                                                                        onMouseLeave={() => {
                                                                            closeCollapsedApplicationsMenuWithDelay()
                                                                        }}
                                                                    >
                                                                        <Box className="app-shell-collapsed-submenu-list">
                                                                            {applicationSubNavigation.map((subItem) => (
                                                                                <ListItemButton
                                                                                    component={NavLink}
                                                                                    key={subItem.key}
                                                                                    className={`app-shell-collapsed-submenu-item ${subItem.active ? 'active' : ''}`}
                                                                                    to={subItem.key === 'myapps' ? myAppsNavigationTarget : subItem.to}
                                                                                    onClick={() => {
                                                                                        setCollapsedApplicationsAnchor(null)
                                                                                    }}
                                                                                >
                                                                                    <Box className="app-shell-collapsed-submenu-icon" aria-hidden="true">
                                                                                        <ShellNavIcon segment={subItem.icon} />
                                                                                    </Box>
                                                                                    <Typography className="app-shell-collapsed-submenu-label">
                                                                                        {subItem.label}
                                                                                    </Typography>
                                                                                </ListItemButton>
                                                                            ))}
                                                                        </Box>
                                                                    </Paper>
                                                                </Popper>
                                                            ) : null}
                                                        </Box>
                                                    )
                                                }

                                                if (item.segment === 'ai') {
                                                    return (
                                                        <Box key={item.segment} className="app-shell-nav-group">
                                                            <ListItemButton
                                                                className={`app-shell-nav-item app-shell-nav-item--parent ${(isAiContext || Boolean(collapsedAiAnchor)) ? 'active' : ''}`}
                                                                component={NavLink}
                                                                to="/ai/agents"
                                                                onMouseEnter={(event) => {
                                                                    if (isNavCollapsed) {
                                                                        openCollapsedAiMenu(event.currentTarget)
                                                                    }
                                                                }}
                                                                onMouseLeave={() => {
                                                                    if (isNavCollapsed) {
                                                                        closeCollapsedAiMenuWithDelay()
                                                                    }
                                                                }}
                                                                onClick={(event) => {
                                                                    if (!isNavCollapsed) {
                                                                        if (isAiContext) {
                                                                            event.preventDefault()
                                                                            setAiExpanded((current) => !current)
                                                                        } else {
                                                                            setAiExpanded(true)
                                                                        }
                                                                    }
                                                                }}
                                                            >
                                                                <Box className="app-shell-nav-item-leading" aria-hidden="true">
                                                                    <Box className="app-shell-nav-item-icon">
                                                                        <ShellNavIcon segment={item.segment} />
                                                                    </Box>
                                                                    {isNavCollapsed ? (
                                                                        <Box className="app-shell-nav-item-collapsed-indicator">
                                                                            <ChevronSmallRightIcon />
                                                                        </Box>
                                                                    ) : null}
                                                                </Box>
                                                                <Typography className="app-shell-nav-item-label" variant="body2">
                                                                    {t(`nav.${item.pageKey}.label`)}
                                                                </Typography>
                                                                {!isNavCollapsed ? (
                                                                    <Box
                                                                        className="app-shell-nav-item-trailing"
                                                                        aria-hidden="true"
                                                                        onClick={(event) => {
                                                                            event.preventDefault()
                                                                            event.stopPropagation()
                                                                            setAiExpanded((currentValue) => !currentValue)
                                                                        }}
                                                                    >
                                                                        {aiExpanded ? <ExpandMoreIcon /> : <ChevronSmallRightIcon />}
                                                                    </Box>
                                                                ) : null}
                                                            </ListItemButton>

                                                            {!isNavCollapsed && aiExpanded ? (
                                                                <Box className="app-shell-subnav">
                                                                    {aiSubNavigation.map((subItem) => (
                                                                        <ListItemButton
                                                                            component={NavLink}
                                                                            key={subItem.key}
                                                                            className={`app-shell-nav-item app-shell-nav-item--secondary ${subItem.active ? 'active' : ''}`}
                                                                            to={subItem.to}
                                                                        >
                                                                            <Box className="app-shell-nav-item-icon" aria-hidden="true">
                                                                                <ShellNavIcon segment={subItem.icon} />
                                                                            </Box>
                                                                            <Typography className="app-shell-nav-item-label app-shell-nav-item-label--secondary" variant="body2">
                                                                                {subItem.label}
                                                                            </Typography>
                                                                        </ListItemButton>
                                                                    ))}
                                                                </Box>
                                                            ) : null}

                                                            {isNavCollapsed ? (
                                                                <Popper
                                                                    anchorEl={collapsedAiAnchor}
                                                                    open={Boolean(collapsedAiAnchor)}
                                                                    placement="right"
                                                                    sx={{ zIndex: 1400 }}
                                                                    modifiers={[
                                                                        {
                                                                            name: 'offset',
                                                                            options: {
                                                                                offset: [0, 0],
                                                                            },
                                                                        },
                                                                    ]}
                                                                >
                                                                    <Paper
                                                                        elevation={0}
                                                                        className={`app-shell-collapsed-submenu app-shell-collapsed-submenu--${colorMode}`}
                                                                        onMouseEnter={() => {
                                                                            if (collapsedAiCloseTimerRef.current) {
                                                                                window.clearTimeout(collapsedAiCloseTimerRef.current)
                                                                                collapsedAiCloseTimerRef.current = null
                                                                            }
                                                                        }}
                                                                        onMouseLeave={() => {
                                                                            closeCollapsedAiMenuWithDelay()
                                                                        }}
                                                                    >
                                                                        <Box className="app-shell-collapsed-submenu-list">
                                                                            {aiSubNavigation.map((subItem) => (
                                                                                <ListItemButton
                                                                                    component={NavLink}
                                                                                    key={subItem.key}
                                                                                    className={`app-shell-collapsed-submenu-item ${subItem.active ? 'active' : ''}`}
                                                                                    to={subItem.to}
                                                                                    onClick={() => {
                                                                                        setCollapsedAiAnchor(null)
                                                                                    }}
                                                                                >
                                                                                    <Box className="app-shell-collapsed-submenu-icon" aria-hidden="true">
                                                                                        <ShellNavIcon segment={subItem.icon} />
                                                                                    </Box>
                                                                                    <Typography className="app-shell-collapsed-submenu-label">
                                                                                        {subItem.label}
                                                                                    </Typography>
                                                                                </ListItemButton>
                                                                            ))}
                                                                        </Box>
                                                                    </Paper>
                                                                </Popper>
                                                            ) : null}
                                                        </Box>
                                                    )
                                                }

                                                return (
                                                    <ListItemButton
                                                        component={NavLink}
                                                        key={item.segment}
                                                        className="app-shell-nav-item"
                                                        to={item.segment === 'myapps' ? myAppsNavigationTarget : item.segment === 'terminal' ? (terminalRoute ? `${location.pathname}${location.search}` : sessionStorage.getItem('websoft9:app-files-route') || '/terminal') : `/${item.segment}`}
                                                    >
                                                        <Box className="app-shell-nav-item-icon" aria-hidden="true">
                                                            <ShellNavIcon segment={item.segment} />
                                                        </Box>
                                                        <Typography className="app-shell-nav-item-label" variant="body2">
                                                            {t(`nav.${item.pageKey}.label`)}
                                                        </Typography>
                                                    </ListItemButton>
                                                )
                                            })}
                                        </List>
                                    </Box>
                                ))}
                            </Box>

                            {!isMobileViewport ? (
                                <Box className="app-shell-sidebar-bottom">
                                    <ListItemButton
                                        className="app-shell-nav-item app-shell-nav-item--collapse"
                                        onClick={() => setNavCollapsed((v) => !v)}
                                        aria-label={navCollapsed ? t('navigation.expand', { defaultValue: 'Expand menu' }) : t('navigation.collapse', { defaultValue: 'Collapse menu' })}
                                    >
                                        <Box className="app-shell-nav-item-icon" aria-hidden="true">
                                            {navCollapsed ? <SidebarExpandIcon /> : <SidebarCollapseIcon />}
                                        </Box>
                                        {!navCollapsed && (
                                            <Typography className="app-shell-nav-item-label" variant="body2">
                                                {t('navigation.collapse', { defaultValue: 'Collapse' })}
                                            </Typography>
                                        )}
                                    </ListItemButton>
                                </Box>
                            ) : null}
                        </Box>
                    </Box>

                    <Box className="app-shell-content">
                        <Box className="app-shell-topbar">
                            {!mobileNavOpen ? (
                                <Button
                                    color="inherit"
                                    onClick={() => setMobileNavOpen(true)}
                                    className="app-shell-icon-button app-shell-hamburger"
                                    aria-label={t('navigation.expand', { defaultValue: 'Open navigation' })}
                                    title={t('navigation.expand', { defaultValue: 'Open navigation' })}
                                >
                                    <MenuIcon />
                                </Button>
                            ) : null}
                            <Box className="app-shell-topbar-actions">
                                {upgradeNotice ? (
                                    <Button
                                        color="inherit"
                                        onClick={(event) => {
                                            setUpgradeMenuAnchor(event.currentTarget)
                                        }}
                                        size="small"
                                        className="app-shell-topbar-pill app-shell-topbar-pill--upgrade"
                                        aria-label={upgradeNotice.readyToInstall ? t('upgradeNotice.readyTitle') : t('upgradeNotice.title')}
                                        title={upgradeNotice.readyToInstall ? t('upgradeNotice.readyTitle') : t('upgradeNotice.title')}
                                        startIcon={<UpdateIcon />}
                                    >
                                        <span className="app-shell-topbar-pill-label">{t('upgradeNotice.badge')}</span>
                                    </Button>
                                ) : null}
                                <Button
                                    color="inherit"
                                    onClick={() => {
                                        setAiDrawerInitialInput(null)
                                        setAiDrawerPageContext(
                                            aiPageContextOverride ?? captureAiPageContext(location.pathname, location.search),
                                        )
                                        setAiDrawerOpen(true)
                                    }}
                                    size="small"
                                    className={`app-shell-topbar-pill app-shell-topbar-pill--ai${isAiContext || aiDrawerOpen ? ' app-shell-topbar-pill--active' : ''}`}
                                    aria-label={t('aiAssistant.askAi')}
                                    aria-expanded={aiDrawerOpen}
                                    title={t('aiAssistant.askAi')}
                                    startIcon={<ShellNavIcon segment="ai" />}
                                >
                                    <span className="app-shell-topbar-pill-label">{t('aiAssistant.topbarAi')}</span>
                                </Button>
                                <Button
                                    aria-label={t('preferences.language')}
                                    className="app-shell-topbar-pill app-shell-topbar-pill--icon"
                                    color="inherit"
                                    onClick={(event) => {
                                        setLocaleMenuAnchor(event.currentTarget)
                                    }}
                                    size="small"
                                    startIcon={<GlobeIcon />}
                                    title={t('preferences.language')}
                                />
                                <Button
                                    aria-label={t('preferences.appearance')}
                                    className="app-shell-topbar-pill app-shell-topbar-pill--appearance app-shell-topbar-pill--icon"
                                    color="inherit"
                                    onClick={(event) => {
                                        setAppearanceMenuAnchor(event.currentTarget)
                                    }}
                                    size="small"
                                    startIcon={colorMode === 'light' ? <SunIcon /> : <MoonIcon />}
                                    title={t('preferences.appearance')}
                                />
                                <Button
                                    aria-label={t('user.menu.profile')}
                                    className="app-shell-user-trigger app-shell-user-trigger--topbar"
                                    color="inherit"
                                    onClick={(event) => {
                                        if (userMenuAnchor) {
                                            setUserMenuAnchor(null)
                                            return
                                        }

                                        setUserMenuAnchor(event.currentTarget)
                                    }}
                                    size="small"
                                    startIcon={
                                        <Avatar className="app-shell-user-avatar app-shell-user-avatar--topbar">
                                            <PersonIcon />
                                        </Avatar>
                                    }
                                    title={currentUserLabel}
                                />
                            </Box>
                        </Box>
                        <Box
                            component="main"
                            className={`app-shell-main ${location.pathname === '/dashboard' ? 'app-shell-main--dashboard' : ''} ${activeIntegrationRoute ? 'app-shell-main--integration' : ''} ${useWhiteWorkspaceSurface ? 'app-shell-main--white-surface' : ''}`}
                            id="app-shell-main"
                            sx={{
                                px: activeIntegrationRoute || aiAgentsRoute ? 0 : { xs: 2, md: 3 },
                                py: activeIntegrationRoute || aiAgentsRoute ? 0 : terminalRoute ? { xs: 1, md: 1.25 } : location.pathname === '/dashboard' ? { xs: 2, md: 2.25 } : { xs: 2.5, md: 3 },
                                minHeight: activeIntegrationRoute ? 'calc(100dvh - var(--shell-topbar-height) - var(--shell-footer-height, 40px))' : undefined,
                                overflowX: terminalRoute || aiAgentsRoute ? 'hidden' : undefined,
                                overflowY: activeIntegrationRoute || terminalRoute || aiAgentsRoute ? 'hidden' : 'auto',
                            }}
                        >
                            <Box className={`app-shell-main-body ${activeIntegrationRoute ? 'app-shell-main-body--integration' : ''}`}>
                                <PersistentIntegrationWorkspaces />
                                <Suspense fallback={<AppShellRouteFallback />}>
                                    <Outlet />
                                </Suspense>
                            </Box>
                        </Box>

                        <Box component="footer" className={`app-shell-footer ${useWhiteWorkspaceSurface ? 'app-shell-footer--white-surface' : ''}`}>
                            <Box className="app-shell-footer-inner">
                                <Typography component="span" className="app-shell-footer-copy">{platformBrand.copyrightText}</Typography>
                                {footerLinks.map((link) => (
                                    <Box key={link.key} sx={{ display: 'contents' }}>
                                        <span className="app-shell-footer-separator" aria-hidden="true">|</span>
                                        <a className="app-shell-footer-link" href={link.href} rel="noreferrer" target="_blank">
                                            {link.label}
                                        </a>
                                    </Box>
                                ))}
                            </Box>
                        </Box>
                    </Box>
                </Box>

                <Menu
                    anchorEl={upgradeMenuAnchor}
                    open={Boolean(upgradeMenuAnchor)}
                    onClose={() => {
                        setUpgradeMenuAnchor(null)
                    }}
                    sx={{ zIndex: 1700 }}
                    anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
                    transformOrigin={{ vertical: 'top', horizontal: 'right' }}
                    slotProps={{
                        paper: {
                            className: `app-shell-account-menu app-shell-account-menu--${colorMode}`,
                            // Let the card hug its content instead of reserving a fixed, half-empty width.
                            sx: { width: 'auto', minWidth: 0, maxWidth: 'min(260px, calc(100vw - 24px))' },
                        },
                    }}
                >
                    <Box className="app-shell-account-panel">
                        <Typography
                            sx={{
                                px: 1,
                                pt: 0.5,
                                pb: 0.5,
                                fontSize: 15,
                                fontWeight: 600,
                                color: 'var(--account-menu-strong, var(--shell-strong-text))',
                            }}
                        >
                            {upgradeNotice?.readyToInstall ? t('upgradeNotice.readyTitle') : t('upgradeNotice.title')}
                        </Typography>
                        <Typography
                            sx={{
                                px: 1,
                                pb: 1,
                                fontSize: 13,
                                lineHeight: 1.6,
                                whiteSpace: 'normal',
                                color: 'var(--account-menu-subtle, var(--shell-subtle-text))',
                            }}
                        >
                            {upgradeNotice?.readyToInstall
                                ? t('upgradeNotice.readyBody', { version: upgradeNotice?.version })
                                : t('upgradeNotice.body', { version: upgradeNotice?.version, current: upgradeNotice?.currentVersion })}
                        </Typography>
                        <Box sx={{ display: 'flex', gap: 1, px: 1, pb: 0.5 }}>
                            <Button size="small" variant="contained" sx={{ borderRadius: 0 }} onClick={handleGoToUpgrade}>
                                {t('upgradeNotice.action')}
                            </Button>
                            <Button size="small" color="inherit" sx={{ borderRadius: 0 }} onClick={() => { setUpgradeMenuAnchor(null) }}>
                                {t('upgradeNotice.later')}
                            </Button>
                        </Box>
                    </Box>
                </Menu>
                <Menu
                    anchorEl={localeMenuAnchor}
                    open={Boolean(localeMenuAnchor)}
                    onClose={() => {
                        setLocaleMenuAnchor(null)
                    }}
                    sx={{ zIndex: 1700 }}
                    anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
                    transformOrigin={{ vertical: 'top', horizontal: 'right' }}
                    slotProps={{
                        paper: {
                            className: `app-shell-account-menu app-shell-account-menu--${colorMode}`,
                        },
                    }}
                >
                    <Box className="app-shell-account-panel">
                        <Typography className="app-shell-account-section-label">{t('preferences.language')}</Typography>
                        <List disablePadding className="app-shell-account-links">
                            {(['zh-CN', 'en'] as const).map((locale) => {
                                const active = normalizedLocale === locale

                                return (
                                    <ListItemButton
                                        key={locale}
                                        className={`app-shell-account-link ${active ? 'app-shell-account-link--selected' : ''}`}
                                        onClick={() => {
                                            handleSelectLocale(locale)
                                        }}
                                    >
                                        <Box className="app-shell-account-link-icon">
                                            {locale === 'zh-CN' ? <ZhCNIcon /> : <EnIcon />}
                                        </Box>
                                        <Typography className="app-shell-account-link-title">{t(`locales.${locale}`)}</Typography>
                                    </ListItemButton>
                                )
                            })}
                        </List>
                    </Box>
                </Menu>

                <Menu
                    anchorEl={appearanceMenuAnchor}
                    open={Boolean(appearanceMenuAnchor)}
                    onClose={() => {
                        setAppearanceMenuAnchor(null)
                    }}
                    sx={{ zIndex: 1700 }}
                    anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
                    transformOrigin={{ vertical: 'top', horizontal: 'right' }}
                    slotProps={{
                        paper: {
                            className: `app-shell-account-menu app-shell-account-menu--${colorMode}`,
                        },
                    }}
                >
                    <Box className="app-shell-account-panel">
                        <Typography className="app-shell-account-section-label">{t('preferences.appearance')}</Typography>
                        <List disablePadding className="app-shell-account-links">
                            {(['light', 'dark'] as const).map((mode) => {
                                const active = colorMode === mode

                                return (
                                    <ListItemButton
                                        key={mode}
                                        className={`app-shell-account-link ${active ? 'app-shell-account-link--selected' : ''}`}
                                        onClick={() => {
                                            handleSelectColorMode(mode)
                                        }}
                                    >
                                        <Box className="app-shell-account-link-icon">
                                            {mode === 'light' ? <SunIcon /> : <MoonIcon />}
                                        </Box>
                                        <Typography className="app-shell-account-link-title">{t(`preferences.${mode}`)}</Typography>
                                    </ListItemButton>
                                )
                            })}
                        </List>
                    </Box>
                </Menu>

                <Menu
                    anchorEl={userMenuAnchor}
                    open={Boolean(userMenuAnchor)}
                    onClose={() => {
                        setUserMenuAnchor(null)
                    }}
                    sx={{ zIndex: 1700 }}
                    anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
                    transformOrigin={{ vertical: 'top', horizontal: 'right' }}
                    slotProps={{
                        paper: {
                            className: `app-shell-account-menu app-shell-account-menu--${colorMode}`,
                        },
                    }}
                >
                    <Box className="app-shell-account-panel">
                        <Typography className="app-shell-account-section-label">{t('nav.users.label')}</Typography>
                        <List disablePadding className="app-shell-account-links">
                            <ListItemButton
                                className={`app-shell-account-link ${location.pathname.startsWith('/users') ? 'active' : ''}`}
                                onClick={() => {
                                    setUserMenuAnchor(null)
                                    navigate('/users', {
                                        state: {
                                            openCurrentUserEditor: true,
                                            profileDialogNonce: Date.now(),
                                        },
                                    })
                                }}
                            >
                                <Box className="app-shell-account-link-icon"><ShellNavIcon segment="users" /></Box>
                                <Typography className="app-shell-account-link-title">{t('user.menu.profile')}</Typography>
                            </ListItemButton>

                            <ListItemButton
                                className="app-shell-account-link app-shell-account-link--danger"
                                onClick={() => {
                                    if (!status?.enabled || !status.authenticated || isSubmitting) {
                                        return
                                    }

                                    setUserMenuAnchor(null)

                                    void logout().then(() => {
                                        navigate('/auth/login', { replace: true })
                                    })
                                }}
                                disabled={!status?.enabled || !status.authenticated || isSubmitting}
                            >
                                <Box className="app-shell-account-link-icon"><LogoutIcon /></Box>
                                <Typography className="app-shell-account-link-title">{t('user.menu.signOut')}</Typography>
                            </ListItemButton>

                        </List>
                    </Box>
                </Menu>
                <SurfaceFeedbackToast
                    open={Boolean(completedUpgradeVersion)}
                    severity="success"
                    message={completedUpgradeVersion ? t('upgradeCompleted', { version: completedUpgradeVersion }) : ''}
                    onClose={() => setCompletedUpgradeVersion(null)}
                    autoHideDuration={null}
                />
                <AiAssistantDrawer
                    initialInput={aiDrawerInitialInput}
                    onClose={() => {
                        setAiDrawerOpen(false)
                        setAiDrawerInitialInput(null)
                    }}
                    onInitialInputApplied={() => setAiDrawerInitialInput(null)}
                    open={aiDrawerOpen}
                    pageContext={aiDrawerPageContext}
                />
            </Box>
        </AiPageContextOverrideContext.Provider>
    )
}