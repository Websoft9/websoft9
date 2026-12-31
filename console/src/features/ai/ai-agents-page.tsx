import { Alert, Box, CircularProgress, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Bot, ChevronRight, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { fetchAiAgents, type AiAgent } from './ai-api'

function localizedAgentName(agent: AiAgent) {
    return agent.id === 'opencode' ? 'OpenCode' : agent.name
}

function agentDescription(agent: AiAgent, t: (key: string) => string) {
    if (agent.id === 'opencode') {
        return t('aiAssistant.pages.agents.opencodeDescription')
    }
    return agent.description
}

export function AiAgentsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const navigate = useNavigate()
    const agentsQuery = useQuery({
        queryKey: ['ai-agents'],
        queryFn: fetchAiAgents,
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
        refetchInterval: (query) => {
            const data = query.state.data
            if (!data) {
                return false
            }
            return data.length === 0 && query.state.dataUpdateCount < 8 ? 1000 : false
        },
    })
    const agents = agentsQuery.data ?? []
    const cardShadow =
        colorMode === 'dark'
            ? '0 12px 28px rgba(2, 6, 23, 0.28)'
            : '0 10px 26px rgba(15, 23, 42, 0.08)'

    const openAgent = (agent: AiAgent) => {
        navigate(`/ai/agents/${encodeURIComponent(agent.id)}`)
    }

    return (
        <Box sx={{ width: '100%', pb: 2 }}>
            <PageDescriptionHeader
                description={t('aiAssistant.pages.agents.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiAgents.label')}
                titleColor={palette.text}
            />

            {agentsQuery.isLoading || (agentsQuery.isFetching && agents.length === 0) ? (
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', py: 2 }}>
                    <CircularProgress size={16} sx={{ color: palette.subtleText }} />
                    <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                        {t('aiAssistant.pages.agents.loading')}
                    </Typography>
                </Stack>
            ) : agentsQuery.isError ? (
                <Alert
                    severity="warning"
                    sx={{ borderColor: palette.borderStrong, color: palette.text }}
                    variant="outlined"
                >
                    {t('aiAssistant.pages.agents.error')}
                </Alert>
            ) : (
                <Box
                    sx={{
                        display: 'grid',
                        gap: 2,
                        gridTemplateColumns: {
                            xs: 'minmax(0, 1fr)',
                            md: 'repeat(2, minmax(0, 1fr))',
                            xl: 'repeat(3, minmax(0, 1fr))',
                        },
                    }}
                >
                    {agents.map((agent) => {
                        const name = localizedAgentName(agent)
                        const builtin = agent.builtin || agent.id === 'opencode'
                        const active = agent.active
                        return (
                            <Box
                                aria-label={t('aiAssistant.pages.agents.openAgent', { name })}
                                key={agent.id}
                                onClick={() => openAgent(agent)}
                                onKeyDown={(event) => {
                                    if (event.key === 'Enter' || event.key === ' ') {
                                        event.preventDefault()
                                        openAgent(agent)
                                    }
                                }}
                                role="button"
                                sx={{
                                    backgroundColor: palette.panelBg,
                                    border: `1px solid ${palette.borderStrong}`,
                                    borderRadius: '2px',
                                    boxShadow: cardShadow,
                                    cursor: 'pointer',
                                    display: 'flex',
                                    flexDirection: 'column',
                                    gap: 1.5,
                                    minHeight: 216,
                                    outline: 'none',
                                    p: 2.25,
                                    transition:
                                        'transform 150ms ease, box-shadow 150ms ease, border-color 150ms ease',
                                    '&:hover, &:focus-visible': {
                                        borderColor: palette.accent,
                                        boxShadow:
                                            colorMode === 'dark'
                                                ? '0 16px 34px rgba(2, 6, 23, 0.36)'
                                                : '0 14px 30px rgba(15, 23, 42, 0.12)',
                                        transform: 'translateY(-1px)',
                                    },
                                }}
                                tabIndex={0}
                            >
                                <Stack
                                    direction="row"
                                    spacing={1}
                                    sx={{ alignItems: 'flex-start', justifyContent: 'space-between' }}
                                >
                                    <Box
                                        sx={{
                                            alignItems: 'center',
                                            backgroundColor: palette.accentSoft,
                                            border: `1px solid ${palette.border}`,
                                            color: palette.accent,
                                            display: 'flex',
                                            flexShrink: 0,
                                            height: 48,
                                            justifyContent: 'center',
                                            width: 48,
                                        }}
                                    >
                                        <Bot size={24} />
                                    </Box>
                                    <Stack
                                        direction="row"
                                        spacing={0.75}
                                        sx={{ alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}
                                    >
                                        {builtin ? (
                                            <Box
                                                component="span"
                                                sx={{
                                                    backgroundColor: palette.accentSoft,
                                                    border: `1px solid ${palette.border}`,
                                                    color: palette.accent,
                                                    fontSize: 11,
                                                    fontWeight: 600,
                                                    lineHeight: 1.4,
                                                    px: 0.75,
                                                    py: 0.15,
                                                }}
                                            >
                                                {t('aiAssistant.pages.agents.builtin')}
                                            </Box>
                                        ) : null}
                                        <Stack
                                            direction="row"
                                            spacing={0.5}
                                            sx={{ alignItems: 'center' }}
                                        >
                                            <Box
                                                sx={{
                                                    backgroundColor: active
                                                        ? 'var(--ds-color-success-text)'
                                                        : palette.subtleText,
                                                    borderRadius: '50%',
                                                    height: 6,
                                                    width: 6,
                                                }}
                                            />
                                            <Typography sx={{ color: palette.subtleText, fontSize: 11.5 }}>
                                                {active
                                                    ? t('aiAssistant.pages.agents.statusActive')
                                                    : t('aiAssistant.pages.agents.statusUnavailable')}
                                            </Typography>
                                        </Stack>
                                    </Stack>
                                </Stack>

                                <Box sx={{ flex: 1, minWidth: 0 }}>
                                    <Typography sx={{ color: palette.text, fontSize: 17, fontWeight: 700 }}>
                                        {name}
                                    </Typography>
                                    <Typography sx={{ color: palette.subtleText, fontSize: 12, mt: 0.35 }}>
                                        {agent.provider_name || agent.provider}
                                    </Typography>
                                    <Typography
                                        sx={{
                                            color: palette.subtleText,
                                            fontSize: 13,
                                            lineHeight: 1.65,
                                            mt: 1,
                                            display: '-webkit-box',
                                            WebkitLineClamp: 2,
                                            WebkitBoxOrient: 'vertical',
                                            overflow: 'hidden',
                                        }}
                                    >
                                        {agentDescription(agent, t)}
                                    </Typography>
                                </Box>

                                <Stack
                                    direction="row"
                                    sx={{
                                        alignItems: 'center',
                                        borderTop: `1px solid ${palette.border}`,
                                        justifyContent: 'flex-end',
                                        pt: 1.25,
                                    }}
                                >
                                    <Stack
                                        direction="row"
                                        spacing={0.5}
                                        sx={{ alignItems: 'center', color: palette.accent, fontSize: 12.5, fontWeight: 600 }}
                                    >
                                        {t('aiAssistant.pages.agents.enter')}
                                        <ChevronRight size={14} />
                                    </Stack>
                                </Stack>
                            </Box>
                        )
                    })}

                    <Box
                        sx={{
                            alignItems: 'center',
                            backgroundColor: palette.panelSoft,
                            border: `1px dashed ${palette.borderStrong}`,
                            borderRadius: '2px',
                            display: 'flex',
                            flexDirection: 'column',
                            justifyContent: 'center',
                            minHeight: 216,
                            p: 2.25,
                            textAlign: 'center',
                        }}
                    >
                        <Box
                            sx={{
                                alignItems: 'center',
                                border: `1px solid ${palette.border}`,
                                color: palette.subtleText,
                                display: 'flex',
                                height: 40,
                                justifyContent: 'center',
                                width: 40,
                            }}
                        >
                            <Plus size={18} />
                        </Box>
                        <Typography sx={{ color: palette.text, fontSize: 14, fontWeight: 600, mt: 1.25 }}>
                            {t('aiAssistant.pages.agents.moreTitle')}
                        </Typography>
                        <Typography
                            sx={{
                                color: palette.subtleText,
                                fontSize: 12.5,
                                lineHeight: 1.6,
                                mt: 0.5,
                                maxWidth: 280,
                            }}
                        >
                            {t('aiAssistant.pages.agents.moreDescription')}
                        </Typography>
                        <Typography
                            sx={{
                                border: `1px solid ${palette.border}`,
                                color: palette.subtleText,
                                fontSize: 11,
                                mt: 1.25,
                                px: 0.75,
                                py: 0.15,
                            }}
                        >
                            {t('aiAssistant.pages.agents.comingSoon')}
                        </Typography>
                    </Box>
                </Box>
            )}
        </Box>
    )
}
