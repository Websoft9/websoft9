import { Box, Drawer, IconButton, Stack, Typography } from '@mui/material'
import { Sparkles, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'
import type { AiPageContext } from './ai-page-context'

type AiAssistantDrawerProps = {
    open: boolean
    onClose: () => void
    pageContext?: AiPageContext | null
    initialInput?: string | null
    onInitialInputApplied?: () => void
}

export function AiAssistantDrawer({
    open,
    onClose,
    pageContext = null,
    initialInput = null,
    onInitialInputApplied,
}: AiAssistantDrawerProps) {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')

    const headerIconSx = {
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
    }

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
                        {t('aiAssistant.askAi')}
                    </Typography>
                </Stack>
                <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center' }}>
                    <IconButton
                        aria-label={t('aiAssistant.close')}
                        onClick={onClose}
                        size="small"
                        sx={headerIconSx}
                    >
                        <X size={16} />
                    </IconButton>
                </Stack>
            </Stack>
            <Box sx={{ flex: 1, minHeight: 0 }}>
                <AiChat
                    compact
                    initialInput={initialInput}
                    onInitialInputApplied={onInitialInputApplied}
                    pageContext={pageContext}
                />
            </Box>
        </Drawer>
    )
}
