import {
    Alert,
    Box,
    Button,
    CircularProgress,
    IconButton,
    Stack,
    Tooltip,
    Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link as RouterLink, useLocation, useParams, useSearchParams } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'
import { fetchAiAgents, type AiAgent } from './ai-api'
import type { AiPageContext } from './ai-page-context'

function localizedAgentName(agent: AiAgent) {
    return agent.id === 'opencode' ? 'OpenCode' : agent.name
}

export function AiAgentDetailPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const { agentId } = useParams<{ agentId: string }>()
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
    const [searchParams, setSearchParams] = useSearchParams()
    const location = useLocation()
    const locationState = location.state as { aiPageContext?: AiPageContext } | null
    const pageContext = locationState?.aiPageContext ?? null
    const initialSessionId = searchParams.get('session')?.trim() || undefined
    const initialPrompt = searchParams.get('prompt')?.trim() || null
    const agents = agentsQuery.data ?? []
    const selectedAgent = agents.find((agent) => agent.id === agentId) ?? null
    const agentDescription = selectedAgent
        ? selectedAgent.id === 'opencode'
            ? t('aiAssistant.pages.agents.opencodeDescription')
            : selectedAgent.description
        : null

    const clearInitialPrompt = () => {
        if (!searchParams.has('prompt')) {
            return
        }
        const nextParams = new URLSearchParams(searchParams)
        nextParams.delete('prompt')
        setSearchParams(nextParams, { replace: true })
    }

    return (
        <Box
            sx={{
                display: 'flex',
                flexDirection: 'column',
                height: '100%',
                minHeight: 0,
                width: '100%',
            }}
        >
            <Box
                sx={{
                    borderBottom: `1px solid ${palette.border}`,
                    flexShrink: 0,
                    px: { xs: 2, md: 3 },
                    py: { xs: 1, md: 1.25 },
                }}
            >
                <Stack direction="row" spacing={1.25} sx={{ alignItems: 'center', minWidth: 0 }}>
                    <Tooltip title={t('aiAssistant.pages.agents.backToList')}>
                        <IconButton
                            aria-label={t('aiAssistant.pages.agents.backToList')}
                            component={RouterLink}
                            size="small"
                            sx={{
                                border: `1px solid ${palette.border}`,
                                borderRadius: 0,
                                color: palette.subtleText,
                                flexShrink: 0,
                                height: 32,
                                width: 32,
                                '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                            }}
                            to="/ai/agents"
                        >
                            <ArrowLeft size={16} />
                        </IconButton>
                    </Tooltip>
                    <Box sx={{ flex: 1, minWidth: 0 }}>
                        <Stack direction="row" spacing={0.75} sx={{ alignItems: 'center', minWidth: 0 }}>
                            <Typography
                                noWrap
                                sx={{ color: palette.text, fontSize: 16, fontWeight: 600 }}
                            >
                                {selectedAgent ? localizedAgentName(selectedAgent) : t('nav.aiAgents.label')}
                            </Typography>
                            {selectedAgent?.builtin ? (
                                <Box
                                    component="span"
                                    sx={{
                                        backgroundColor: palette.accentSoft,
                                        border: `1px solid ${palette.border}`,
                                        color: palette.accent,
                                        flexShrink: 0,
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
                        </Stack>
                        {agentDescription ? (
                            <Typography
                                noWrap
                                sx={{ color: palette.subtleText, fontSize: 12.5, mt: 0.25 }}
                                title={agentDescription}
                            >
                                {agentDescription}
                            </Typography>
                        ) : null}
                    </Box>
                </Stack>
            </Box>

            {agentsQuery.isLoading || (agentsQuery.isFetching && agents.length === 0) ? (
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', px: { xs: 2, md: 3 }, py: 2 }}>
                    <CircularProgress size={16} sx={{ color: palette.subtleText }} />
                    <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                        {t('aiAssistant.pages.agents.loading')}
                    </Typography>
                </Stack>
            ) : agentsQuery.isError ? (
                <Alert severity="warning" variant="outlined" sx={{ borderColor: palette.borderStrong, color: palette.text, mx: { xs: 2, md: 3 }, my: 2 }}>
                    {t('aiAssistant.pages.agents.error')}
                </Alert>
            ) : !selectedAgent ? (
                <Stack
                    spacing={1.5}
                    sx={{ alignItems: 'center', justifyContent: 'center', flex: 1, px: 2, py: 4, textAlign: 'center' }}
                >
                    <Typography sx={{ color: palette.text, fontSize: 15, fontWeight: 600 }}>
                        {t('aiAssistant.pages.agents.notFound')}
                    </Typography>
                    <Button
                        component={RouterLink}
                        size="small"
                        sx={{
                            borderColor: palette.border,
                            borderRadius: 0,
                            color: palette.text,
                            fontSize: 12.5,
                            fontWeight: 600,
                            minHeight: 32,
                            px: 1.25,
                            textTransform: 'none',
                            '&:hover': { backgroundColor: palette.panelSoft, borderColor: palette.accent },
                        }}
                        to="/ai/agents"
                        variant="outlined"
                    >
                        {t('aiAssistant.pages.agents.backToList')}
                    </Button>
                </Stack>
            ) : (
                <Box
                    sx={{
                        display: 'flex',
                        flex: 1,
                        minHeight: 0,
                        minWidth: 0,
                        overflow: 'hidden',
                        width: '100%',
                    }}
                >
                    <AiChat
                        agentId={selectedAgent.id}
                        initialInput={initialPrompt}
                        initialSessionId={initialSessionId}
                        key={selectedAgent.id}
                        onInitialInputApplied={clearInitialPrompt}
                        pageContext={pageContext}
                    />
                </Box>
            )}
        </Box>
    )
}
