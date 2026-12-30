import { Box, Button, Menu, MenuItem, Stack, Typography } from '@mui/material'
import { ChevronDown, CircleAlert, TriangleAlert } from 'lucide-react'
import { Fragment, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import type { SurfacePalette } from '../../shared/design-system/surface-theme'
import {
    AiApiError,
    aiErrorMessageKey,
    type AiPermissionDecision,
    type AiPermissionRequest,
} from './ai-api'

type AiPermissionCardProps = {
    permission: AiPermissionRequest
    palette: SurfacePalette
    onReply: (requestId: string, decision: AiPermissionDecision) => Promise<unknown>
    queueIndex?: number
    queueTotal?: number
}

function stringValue(value: unknown): string {
    if (typeof value === 'string') {
        return value.trim()
    }
    if (typeof value === 'number') {
        return String(value)
    }
    return ''
}

export function AiPermissionCard({
    permission,
    palette,
    onReply,
    queueIndex = 1,
    queueTotal = 1,
}: AiPermissionCardProps) {
    const { t } = useTranslation('shell')
    const [busy, setBusy] = useState<AiPermissionDecision | null>(null)
    const [errorCode, setErrorCode] = useState<string | null>(null)
    const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)
    const cardRef = useRef<HTMLDivElement | null>(null)
    useEffect(() => {
        cardRef.current?.focus({ preventScroll: true })
    }, [])
    const input = permission.input ?? {}
    const appId = stringValue(input.app_id)
    const endpointId = stringValue(input.endpoint_id)
    const titleKeys: Record<string, string> = {
        'apps.start': 'aiAssistant.permissions.startAppTitle',
        'apps.stop': 'aiAssistant.permissions.stopAppTitle',
        'apps.restart': 'aiAssistant.permissions.restartAppTitle',
        'apps.install': 'aiAssistant.permissions.installAppTitle',
        'apps.cancel_install': 'aiAssistant.permissions.cancelInstallTitle',
        'apps.redeploy': 'aiAssistant.permissions.redeployAppTitle',
        'apps.uninstall': 'aiAssistant.permissions.uninstallAppTitle',
        'app_access.domains_update': 'aiAssistant.permissions.domainsUpdateTitle',
        'app_access.root_url_update': 'aiAssistant.permissions.rootUrlUpdateTitle',
        'app_access.ports_update': 'aiAssistant.permissions.portsUpdateTitle',
        'app_access.certs_add': 'aiAssistant.permissions.certsAddTitle',
    }
    const titleKey = permission.tool_name ? titleKeys[permission.tool_name] : undefined
    const title = titleKey
        ? t(titleKey)
        : t('aiAssistant.permissions.genericTitle', {
            tool: permission.tool_name || permission.action,
        })
    const isHighRisk = permission.risk_level === 'R3'
    const detailItems: Array<{ key: string; label: string; value: string }> = []
    if (appId) {
        detailItems.push({ key: 'app', label: t('aiAssistant.permissions.appId'), value: appId })
    }
    if (endpointId) {
        detailItems.push({ key: 'endpoint', label: t('aiAssistant.permissions.endpointId'), value: endpointId })
    }
    const appName = stringValue(input.app_name)
    const version = stringValue(input.version)
    const dist = stringValue(input.dist)
    if (appName || version) {
        const packageParts = [appName, version, dist ? `(${dist})` : ''].filter(Boolean)
        detailItems.push({
            key: 'package',
            label: t('aiAssistant.permissions.package'),
            value: packageParts.join(' '),
        })
    }
    const domainNames = Array.isArray(input.domain_names)
        ? input.domain_names.map(stringValue).filter(Boolean)
        : []
    if (domainNames.length > 0) {
        detailItems.push({
            key: 'domains',
            label: t('aiAssistant.permissions.domains'),
            value: domainNames.join(', '),
        })
    }
    const domainName = stringValue(input.domain_name)
    if (domainName) {
        detailItems.push({ key: 'domain', label: t('aiAssistant.permissions.domain'), value: domainName })
    }
    if (Array.isArray(input.groups) && input.groups.length > 0) {
        const groups = input.groups
            .map((group) => {
                if (!group || typeof group !== 'object') {
                    return ''
                }
                const record = group as Record<string, unknown>
                const service = stringValue(record.service)
                const containerPort = stringValue(record.container_port)
                const protocol = stringValue(record.protocol) || 'tcp'
                const target = `${service ? `${service}:` : ''}${containerPort}/${protocol}`
                const mappedPort = record.mapped_port
                if (mappedPort === null || mappedPort === undefined) {
                    return `${target} (${t('aiAssistant.permissions.portClosed')})`
                }
                return `${stringValue(mappedPort)} -> ${target}`
            })
            .filter(Boolean)
        if (groups.length > 0) {
            detailItems.push({
                key: 'ports',
                label: t('aiAssistant.permissions.ports'),
                value: groups.join('; '),
            })
        }
    }
    if (typeof input.purge_data === 'boolean') {
        detailItems.push({
            key: 'data',
            label: t('aiAssistant.permissions.appData'),
            value: input.purge_data
                ? t('aiAssistant.permissions.purgeData')
                : t('aiAssistant.permissions.keepData'),
        })
    }
    if (input.pull_image === true) {
        detailItems.push({
            key: 'image',
            label: t('aiAssistant.permissions.image'),
            value: t('aiAssistant.permissions.pullImage'),
        })
    }
    const email = stringValue(input.email)
    if (email) {
        detailItems.push({ key: 'email', label: t('aiAssistant.permissions.email'), value: email })
    }
    const hasAppDetails = detailItems.length > 0
    const genericDetail = permission.message || t('aiAssistant.permissions.confirmHint')

    const reply = async (decision: AiPermissionDecision) => {
        setBusy(decision)
        setErrorCode(null)
        try {
            await onReply(permission.id, decision)
        } catch (error) {
            setErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
        } finally {
            setBusy(null)
        }
    }

    const primaryButtonSx = {
        backgroundColor: palette.accent,
        borderRadius: 0,
        boxShadow: 'none',
        color: palette.accentContrast,
        fontSize: 12.5,
        fontWeight: 600,
        minHeight: 30,
        px: 1.5,
        textTransform: 'none' as const,
        '&:hover': { backgroundColor: palette.accent, boxShadow: 'none', filter: 'brightness(0.96)' },
        '&.Mui-disabled': { backgroundColor: palette.actionBg, color: palette.placeholderText },
        '& .MuiButton-startIcon': { marginLeft: 0, marginRight: 0.5 },
    }
    const splitMainButtonSx = {
        ...primaryButtonSx,
        borderTopRightRadius: 0,
        borderBottomRightRadius: 0,
    }
    const splitArrowButtonSx = {
        ...primaryButtonSx,
        borderLeft: '1px solid rgba(255, 255, 255, 0.28)',
        borderTopLeftRadius: 0,
        borderBottomLeftRadius: 0,
        minWidth: 28,
        px: 0,
        width: 28,
    }
    const ghostButtonSx = {
        borderRadius: 0,
        color: palette.subtleText,
        fontSize: 12.5,
        fontWeight: 500,
        minHeight: 30,
        px: 1.25,
        textTransform: 'none' as const,
        '&:hover': { backgroundColor: palette.dangerSoft, color: palette.danger },
        '&.Mui-disabled': { color: palette.placeholderText },
        '& .MuiButton-startIcon': { marginLeft: 0, marginRight: 0.5 },
    }

    return (
        <Box
            aria-label={title}
            ref={cardRef}
            role="region"
            sx={{
                backgroundColor: palette.panelBg,
                border: `1px solid ${palette.borderStrong}`,
                borderRadius: 0,
                outline: 'none',
                px: 1.25,
                py: 1,
                width: '100%',
            }}
            tabIndex={-1}
        >
            <Box
                sx={{
                    alignItems: 'center',
                    backgroundColor: palette.panelSoft,
                    border: `1px solid ${palette.border}`,
                    color: palette.subtleText,
                    display: 'flex',
                    fontSize: 12.5,
                    gap: 1,
                    justifyContent: 'space-between',
                    lineHeight: 1.55,
                    minHeight: 32,
                    px: 1.25,
                    py: 0.75,
                }}
            >
                <Box sx={{ minWidth: 0, overflowWrap: 'anywhere' }}>
                    {hasAppDetails ? (
                        detailItems.map((item, index) => (
                            <Fragment key={item.key}>
                                {index > 0 ? (
                                    <Box component="span" sx={{ color: palette.placeholderText, mx: 0.75 }}>
                                        ·
                                    </Box>
                                ) : null}
                                <Box component="span">
                                    {item.label}{' '}
                                    <Box
                                        component="span"
                                        sx={{
                                            color: palette.text,
                                            fontFamily:
                                                'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                                        }}
                                    >
                                        {item.value}
                                    </Box>
                                </Box>
                            </Fragment>
                        ))
                    ) : (
                        <Box component="span">{genericDetail}</Box>
                    )}
                </Box>
                {queueTotal > 1 ? (
                    <Typography sx={{ color: palette.subtleText, flexShrink: 0, fontSize: 11.5, lineHeight: 1.4 }}>
                        {t('aiAssistant.permissions.queuePosition', {
                            current: queueIndex,
                            total: queueTotal,
                        })}
                    </Typography>
                ) : null}
            </Box>
            <Stack
                direction="row"
                spacing={1}
                sx={{
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: 1,
                    justifyContent: 'space-between',
                    mt: 1,
                }}
            >
                <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center', minWidth: 0 }}>
                    <TriangleAlert size={15} style={{ color: palette.warning, flexShrink: 0 }} />
                    <Typography sx={{ color: palette.text, fontSize: 13.5, fontWeight: 600, lineHeight: 1.45 }}>
                        {title}
                    </Typography>
                </Stack>
                <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', flexShrink: 0, ml: 'auto' }}>
                    <Button
                        disabled={busy !== null}
                        disableElevation
                        onClick={() => void reply('reject')}
                        size="small"
                        sx={ghostButtonSx}
                        variant="text"
                    >
                        {busy === 'reject' ? t('aiAssistant.permissions.rejecting') : t('aiAssistant.permissions.reject')}
                    </Button>
                    {isHighRisk ? (
                        <Button
                            disabled={busy !== null}
                            disableElevation
                            onClick={() => void reply('once')}
                            size="small"
                            sx={primaryButtonSx}
                            variant="contained"
                        >
                            {busy === 'once'
                                ? t('aiAssistant.permissions.allowing')
                                : t('aiAssistant.permissions.allow')}
                        </Button>
                    ) : (
                        <Box sx={{ display: 'inline-flex' }}>
                            <Button
                                disabled={busy !== null}
                                disableElevation
                                onClick={() => void reply('always')}
                                size="small"
                                sx={splitMainButtonSx}
                                variant="contained"
                            >
                                {busy === 'always'
                                    ? t('aiAssistant.permissions.allowing')
                                    : t('aiAssistant.permissions.allowInConversation')}
                            </Button>
                            <Button
                                aria-expanded={Boolean(menuAnchor)}
                                aria-haspopup="menu"
                                aria-label={t('aiAssistant.permissions.approvalOptions')}
                                disabled={busy !== null}
                                disableElevation
                                onClick={(event) => setMenuAnchor(event.currentTarget)}
                                size="small"
                                sx={splitArrowButtonSx}
                                variant="contained"
                            >
                                <ChevronDown size={14} />
                            </Button>
                        </Box>
                    )}
                </Stack>
            </Stack>
            <Menu
                anchorEl={menuAnchor}
                anchorOrigin={{ horizontal: 'right', vertical: 'top' }}
                onClose={() => setMenuAnchor(null)}
                open={Boolean(menuAnchor)}
                slotProps={{
                    paper: {
                        sx: {
                            backgroundColor: palette.panelBg,
                            border: `1px solid ${palette.borderStrong}`,
                            borderRadius: 0,
                            boxShadow: '0 12px 28px rgba(15, 23, 42, 0.12)',
                            color: palette.text,
                            minWidth: 132,
                        },
                    },
                }}
                sx={{ zIndex: 2100 }}
                transformOrigin={{ horizontal: 'right', vertical: 'bottom' }}
            >
                <MenuItem
                    disabled={busy !== null}
                    onClick={() => {
                        setMenuAnchor(null)
                        void reply('once')
                    }}
                    sx={{
                        borderRadius: 0,
                        color: palette.text,
                        fontSize: 13,
                        minHeight: 34,
                        px: 1.5,
                        '&:hover': { backgroundColor: palette.panelSoft },
                        '&.Mui-disabled': { color: palette.placeholderText },
                    }}
                >
                    {t('aiAssistant.permissions.allow')}
                </MenuItem>
            </Menu>
            {errorCode ? (
                <Stack direction="row" spacing={0.75} sx={{ alignItems: 'flex-start', color: palette.danger, mt: 1 }}>
                    <CircleAlert size={14} style={{ flexShrink: 0, marginTop: 2 }} />
                    <Typography sx={{ color: 'inherit', fontSize: 12.5, lineHeight: 1.55 }}>
                        {t(aiErrorMessageKey(errorCode), {
                            defaultValue: t('aiAssistant.errors.generic'),
                        })}
                    </Typography>
                </Stack>
            ) : null}
        </Box>
    )
}
