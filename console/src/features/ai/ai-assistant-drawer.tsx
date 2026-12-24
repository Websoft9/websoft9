import { Box, Drawer, IconButton, Stack, Typography } from '@mui/material'
import { Sparkles, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'
import type { AiScope } from './ai-api'

type AiAssistantDrawerProps = {
    open: boolean
    onClose: () => void
    scope: AiScope
    appId?: string
    endpointId?: number
    query?: string
}

export function AiAssistantDrawer({
    open,
    onClose,
    scope,
    appId,
    endpointId,
    query,
}: AiAssistantDrawerProps) {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const contextKey = [scope, appId ?? '', endpointId ?? '', query ?? ''].join('|')

    return (
        <Drawer
            ModalProps={{ sx: { zIndex: 1700 } }}
            anchor="right"
            onClose={onClose}
            open={open}
            slotProps={{
                paper: {
                    sx: {
                        backgroundColor: palette.panelBg,
                        borderLeft: `1px solid ${palette.borderStrong}`,
                        borderRadius: 0,
                        boxShadow:
                            colorMode === 'dark'
                                ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                : '0 16px 40px rgba(15, 23, 42, 0.16)',
                        color: palette.text,
                        display: 'flex',
                        flexDirection: 'column',
                        height: '100%',
                        width: { sm: 460, xs: '100%' },
                    },
                },
            }}
        >
            <Stack
                direction="row"
                sx={{
                    alignItems: 'center',
                    backgroundColor: palette.panelBg,
                    borderBottom: `1px solid ${palette.border}`,
                    flexShrink: 0,
                    gap: 1,
                    justifyContent: 'space-between',
                    px: 2.5,
                    py: 1.5,
                }}
            >
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', minWidth: 0 }}>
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
                    <Typography sx={{ color: palette.text, fontSize: 16, fontWeight: 600, lineHeight: 1.25 }}>
                        {t('aiAssistant.title')}
                    </Typography>
                </Stack>
                <IconButton
                    aria-label={t('aiAssistant.close')}
                    onClick={onClose}
                    size="small"
                    sx={{
                        backgroundColor: palette.panelBg,
                        border: `1px solid ${palette.border}`,
                        borderRadius: 0,
                        color: palette.subtleText,
                        height: 30,
                        width: 30,
                        '&:hover': {
                            backgroundColor: palette.panelSoft,
                            borderColor: palette.borderStrong,
                            color: palette.text,
                        },
                    }}
                >
                    <X size={16} />
                </IconButton>
            </Stack>
            <Box sx={{ flex: 1, minHeight: 0 }}>
                <AiChat
                    key={contextKey}
                    appId={appId}
                    compact
                    endpointId={endpointId}
                    query={query}
                    scope={scope}
                />
            </Box>
        </Drawer>
    )
}
