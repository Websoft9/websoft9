import { Box, Button, Stack, TextField, Typography } from '@mui/material'
import { Blocks, MessageSquareText, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link as RouterLink } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'

const DEPLOY_STEP_KEYS = [
    {
        icon: MessageSquareText,
        title: 'aiAssistant.pages.deploy.stepRequirementTitle',
        body: 'aiAssistant.pages.deploy.stepRequirementBody',
    },
    {
        icon: Sparkles,
        title: 'aiAssistant.pages.deploy.stepRecommendTitle',
        body: 'aiAssistant.pages.deploy.stepRecommendBody',
    },
    {
        icon: Blocks,
        title: 'aiAssistant.pages.deploy.stepDeployTitle',
        body: 'aiAssistant.pages.deploy.stepDeployBody',
    },
] as const

const QUICK_PROMPT_KEYS = [
    'aiAssistant.pages.deploy.quickBlog',
    'aiAssistant.pages.deploy.quickStore',
    'aiAssistant.pages.deploy.quickAnalytics',
    'aiAssistant.pages.deploy.quickTeam',
] as const

export function AiDeployPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const fieldSx = getSurfaceFieldSx(palette, { borderRadius: 0 })
    const [requirement, setRequirement] = useState('')

    const primaryButtonSx = {
        backgroundColor: palette.accent,
        borderRadius: 0,
        boxShadow: 'none',
        color: palette.accentContrast,
        fontSize: 13,
        fontWeight: 600,
        minHeight: 36,
        px: 1.75,
        textTransform: 'none' as const,
        '&:hover': { backgroundColor: palette.accent, filter: 'brightness(0.94)', boxShadow: 'none' },
        '&.Mui-disabled': { backgroundColor: palette.panelMuted, color: palette.placeholderText },
    }
    const secondaryButtonSx = {
        borderColor: palette.borderStrong,
        borderRadius: 0,
        color: palette.text,
        fontSize: 12.5,
        fontWeight: 600,
        minHeight: 36,
        px: 1.5,
        textTransform: 'none' as const,
        '&:hover': { backgroundColor: palette.panelSoft, borderColor: palette.accent },
    }

    const handleRecommend = () => {
        const trimmed = requirement.trim()
        if (!trimmed) {
            return
        }
        window.dispatchEvent(
            new CustomEvent('websoft9:open-ai-assistant', {
                detail: {
                    prompt: t('aiAssistant.pages.deploy.recommendPrompt', { requirement: trimmed }),
                },
            }),
        )
    }

    return (
        <Box sx={{ width: '100%' }}>
            <PageDescriptionHeader
                description={t('aiAssistant.pages.deploy.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiDeploy.label')}
                titleColor={palette.text}
            />

            <Box
                sx={{
                    backgroundColor: palette.panelBg,
                    border: `1px solid ${palette.border}`,
                    p: { xs: 2, md: 2.5 },
                }}
            >
                <Typography sx={{ color: palette.text, fontSize: 14, fontWeight: 600 }}>
                    {t('aiAssistant.pages.deploy.requirementLabel')}
                </Typography>
                <Typography sx={{ color: palette.subtleText, fontSize: 12.5, lineHeight: 1.6, mt: 0.5 }}>
                    {t('aiAssistant.pages.deploy.requirementHelper')}
                </Typography>
                <TextField
                    fullWidth
                    maxRows={6}
                    minRows={3}
                    multiline
                    onChange={(event) => setRequirement(event.target.value)}
                    placeholder={t('aiAssistant.pages.deploy.requirementPlaceholder')}
                    sx={{ ...fieldSx, mt: 1.5 }}
                    value={requirement}
                />
                <Stack
                    direction="row"
                    spacing={0.75}
                    sx={{ alignItems: 'center', flexWrap: 'wrap', gap: 0.75, mt: 1.25 }}
                >
                    <Typography sx={{ color: palette.subtleText, fontSize: 12, fontWeight: 600 }}>
                        {t('aiAssistant.pages.deploy.quickLabel')}
                    </Typography>
                    {QUICK_PROMPT_KEYS.map((key) => (
                        <Button
                            key={key}
                            onClick={() => setRequirement(t(key))}
                            size="small"
                            sx={{
                                backgroundColor: palette.panelSoft,
                                borderColor: palette.border,
                                borderRadius: 0,
                                color: palette.text,
                                fontSize: 12,
                                fontWeight: 500,
                                minHeight: 28,
                                px: 1,
                                textTransform: 'none',
                                '&:hover': { backgroundColor: palette.panelHover, borderColor: palette.accent },
                            }}
                            variant="outlined"
                        >
                            {t(key)}
                        </Button>
                    ))}
                </Stack>
                <Stack
                    direction={{ xs: 'column', sm: 'row' }}
                    spacing={1}
                    sx={{
                        alignItems: { xs: 'stretch', sm: 'center' },
                        justifyContent: 'space-between',
                        mt: 2,
                    }}
                >
                    <Button
                        disabled={!requirement.trim()}
                        onClick={handleRecommend}
                        startIcon={<Sparkles size={15} />}
                        sx={{ ...primaryButtonSx, alignSelf: { xs: 'flex-start', sm: 'auto' } }}
                        variant="contained"
                    >
                        {t('aiAssistant.pages.deploy.recommendButton')}
                    </Button>
                    <Button
                        component={RouterLink}
                        size="small"
                        sx={{ ...secondaryButtonSx, alignSelf: { xs: 'flex-start', sm: 'auto' } }}
                        to="/appstore"
                        variant="outlined"
                    >
                        {t('aiAssistant.pages.deploy.openAppStore')}
                    </Button>
                </Stack>
            </Box>

            <Typography sx={{ color: palette.subtleText, fontSize: 12, fontWeight: 600, mt: 2, mb: 1 }}>
                {t('aiAssistant.pages.deploy.planLabel')}
            </Typography>
            <Box
                sx={{
                    display: 'grid',
                    gap: 1.5,
                    gridTemplateColumns: { xs: '1fr', md: 'repeat(3, minmax(0, 1fr))' },
                }}
            >
                {DEPLOY_STEP_KEYS.map((item, index) => {
                    const Icon = item.icon
                    return (
                        <Box
                            key={item.title}
                            sx={{
                                backgroundColor: palette.panelBg,
                                border: `1px solid ${palette.border}`,
                                p: 2,
                            }}
                        >
                            <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                                <Box
                                    sx={{
                                        alignItems: 'center',
                                        backgroundColor: palette.accentSoft,
                                        border: `1px solid ${palette.border}`,
                                        color: palette.accent,
                                        display: 'flex',
                                        flexShrink: 0,
                                        height: 28,
                                        justifyContent: 'center',
                                        width: 28,
                                    }}
                                >
                                    <Icon size={15} />
                                </Box>
                                <Typography sx={{ color: palette.text, fontSize: 13.5, fontWeight: 600 }}>
                                    {index + 1}. {t(item.title)}
                                </Typography>
                            </Stack>
                            <Typography sx={{ color: palette.subtleText, fontSize: 12.5, lineHeight: 1.65, mt: 1 }}>
                                {t(item.body)}
                            </Typography>
                        </Box>
                    )
                })}
            </Box>
        </Box>
    )
}
