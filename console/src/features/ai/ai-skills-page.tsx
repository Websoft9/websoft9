import {
    Alert,
    Box,
    Button,
    CircularProgress,
    IconButton,
    Stack,
    TextField,
    Tooltip,
    Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Plus, RefreshCw, Search } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import './ai-list-page.css'
import { fetchAiSkills, type AiSkill } from './ai-api'

const SKILL_TEXT_KEYS: Record<string, { name: string; description: string }> = {
    websoft9: {
        name: 'aiAssistant.pages.skills.websoft9Name',
        description: 'aiAssistant.pages.skills.websoft9Description',
    },
    appstore: {
        name: 'aiAssistant.pages.skills.appstoreName',
        description: 'aiAssistant.pages.skills.appstoreDescription',
    },
    'app-install': {
        name: 'aiAssistant.pages.skills.appInstallName',
        description: 'aiAssistant.pages.skills.appInstallDescription',
    },
    myapps: {
        name: 'aiAssistant.pages.skills.myappsName',
        description: 'aiAssistant.pages.skills.myappsDescription',
    },
    'app-access': {
        name: 'aiAssistant.pages.skills.appAccessName',
        description: 'aiAssistant.pages.skills.appAccessDescription',
    },
}

const SKILL_EXAMPLE_KEYS: Record<string, string[]> = {
    websoft9: [
        'aiAssistant.suggestions.globalStatus',
        'aiAssistant.suggestions.globalServices',
    ],
    appstore: [
        'aiAssistant.suggestions.compareApps',
        'aiAssistant.suggestions.searchEcommerce',
    ],
    'app-install': [
        'aiAssistant.suggestions.installChoice',
        'aiAssistant.suggestions.installProgress',
    ],
    myapps: [
        'aiAssistant.suggestions.manageAppsData',
        'aiAssistant.suggestions.globalAttention',
    ],
    'app-access': [
        'aiAssistant.suggestions.manageAccess',
        'aiAssistant.suggestions.manageDomains',
    ],
}

function localizedSkill(skill: AiSkill, t: (key: string) => string) {
    const keys = SKILL_TEXT_KEYS[skill.id]
    if (!keys) {
        return { name: skill.name, description: skill.description }
    }
    return { name: t(keys.name), description: t(keys.description) }
}

export function AiSkillsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const fieldSx = getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 34 })
    const [search, setSearch] = useState('')

    const skillsQuery = useQuery({
        queryKey: ['ai-skills'],
        queryFn: () => fetchAiSkills(),
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
    })
    const skills = skillsQuery.data ?? []
    const filteredSkills = useMemo(() => {
        const keyword = search.trim().toLowerCase()
        if (!keyword) {
            return skills
        }
        return skills.filter((skill) => {
            const text = localizedSkill(skill, t)
            const examples = (SKILL_EXAMPLE_KEYS[skill.id] ?? []).map((key) => t(key).toLowerCase())
            return (
                text.name.toLowerCase().includes(keyword) ||
                text.description.toLowerCase().includes(keyword) ||
                skill.id.toLowerCase().includes(keyword) ||
                examples.some((example) => example.includes(keyword))
            )
        })
    }, [search, skills, t])

    const openChatPrompt = useCallback((prompt: string) => {
        window.dispatchEvent(
            new CustomEvent('websoft9:open-ai-assistant', { detail: { prompt } }),
        )
    }, [])

    return (
        <Box sx={{ width: '100%' }}>
            <PageDescriptionHeader
                actions={(
                    <Button
                        disabled
                        size="small"
                        startIcon={<Plus size={14} />}
                        sx={{
                            borderColor: palette.border,
                            borderRadius: 0,
                            color: palette.subtleText,
                            fontSize: 12.5,
                            fontWeight: 600,
                            minHeight: 32,
                            px: 1.25,
                            textTransform: 'none',
                        }}
                        variant="outlined"
                    >
                        {t('aiAssistant.pages.skills.createSkill')}
                    </Button>
                )}
                description={t('aiAssistant.pages.skills.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiSkills.label')}
                titleColor={palette.text}
            />

            {skillsQuery.isError ? (
                <Alert severity="warning" variant="outlined" sx={{ borderColor: palette.borderStrong, color: palette.text }}>
                    {t('aiAssistant.pages.skills.error')}
                </Alert>
            ) : (
                <Box className="ai-list-panel">
                    <Box className="ai-list-toolbar">
                        <TextField
                            onChange={(event) => setSearch(event.target.value)}
                            placeholder={t('aiAssistant.pages.skills.searchPlaceholder')}
                            size="small"
                            sx={{ ...fieldSx, width: { xs: '100%', sm: 320 } }}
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
                        <Tooltip title={t('aiAssistant.pages.skills.refresh')}>
                            <span>
                                <IconButton
                                    aria-label={t('aiAssistant.pages.skills.refresh')}
                                    disabled={skillsQuery.isFetching}
                                    onClick={() => void skillsQuery.refetch()}
                                    size="small"
                                >
                                    {skillsQuery.isFetching ? (
                                        <CircularProgress color="inherit" size={15} />
                                    ) : (
                                        <RefreshCw size={16} />
                                    )}
                                </IconButton>
                            </span>
                        </Tooltip>
                    </Box>
                    <Box className="ai-list-table-frame">
                        <Box className="ai-list-table ai-skills-table" component="table">
                            <thead>
                                <tr>
                                    <th style={{ width: '16%' }}>{t('aiAssistant.pages.skills.columns.name')}</th>
                                    <th style={{ width: '13%' }}>{t('aiAssistant.pages.skills.columns.skillId')}</th>
                                    <th style={{ width: '42%' }}>{t('aiAssistant.pages.skills.columns.description')}</th>
                                    <th style={{ width: '29%' }}>{t('aiAssistant.pages.skills.columns.examples')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {skillsQuery.isLoading ? (
                                    <tr>
                                        <td colSpan={4}>
                                            <Box className="ai-list-empty">
                                                <Box className="ai-list-loading">
                                                    <CircularProgress size={18} />
                                                    <Typography component="span">
                                                        {t('aiAssistant.pages.skills.loading')}
                                                    </Typography>
                                                </Box>
                                            </Box>
                                        </td>
                                    </tr>
                                ) : filteredSkills.length === 0 ? (
                                    <tr>
                                        <td colSpan={4}>
                                            <Box className="ai-list-empty">
                                                <Typography className="ai-list-empty-title">
                                                    {skills.length === 0
                                                        ? t('aiAssistant.pages.skills.empty')
                                                        : t('aiAssistant.pages.skills.noResults')}
                                                </Typography>
                                            </Box>
                                        </td>
                                    </tr>
                                ) : (
                                    filteredSkills.map((skill) => {
                                        const text = localizedSkill(skill, t)
                                        const exampleKeys = SKILL_EXAMPLE_KEYS[skill.id] ?? []
                                        return (
                                            <tr key={skill.id}>
                                                <td>
                                                    <Stack
                                                        direction="row"
                                                        spacing={0.75}
                                                        sx={{ alignItems: 'center', minWidth: 0 }}
                                                    >
                                                        <Typography
                                                            noWrap
                                                            sx={{
                                                                color: palette.text,
                                                                fontSize: 14,
                                                                fontWeight: 600,
                                                            }}
                                                            title={text.name}
                                                        >
                                                            {text.name}
                                                        </Typography>
                                                        {skill.builtin !== false ? (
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
                                                                {t('aiAssistant.pages.skills.builtin')}
                                                            </Box>
                                                        ) : null}
                                                    </Stack>
                                                </td>
                                                <td className="ai-list-mono" title={skill.id}>
                                                    {skill.id}
                                                </td>
                                                <td title={text.description}>
                                                    <Typography
                                                        noWrap
                                                        sx={{
                                                            color: palette.subtleText,
                                                            fontSize: 13,
                                                            lineHeight: 1.55,
                                                        }}
                                                    >
                                                        {text.description}
                                                    </Typography>
                                                </td>
                                                <td className="ai-list-cell-wrap">
                                                    {exampleKeys.length > 0 ? (
                                                        <Stack
                                                            direction="row"
                                                            spacing={0.75}
                                                            sx={{
                                                                alignItems: 'center',
                                                                flexWrap: 'wrap',
                                                                gap: 0.75,
                                                            }}
                                                        >
                                                            {exampleKeys.slice(0, 2).map((key) => (
                                                                <Button
                                                                    key={key}
                                                                    onClick={() => openChatPrompt(t(key))}
                                                                    size="small"
                                                                    sx={{
                                                                        backgroundColor: palette.panelBg,
                                                                        borderColor: palette.border,
                                                                        borderRadius: 0,
                                                                        color: palette.subtleText,
                                                                        display: 'inline-flex',
                                                                        fontSize: 11.5,
                                                                        fontWeight: 500,
                                                                        maxWidth: '100%',
                                                                        minHeight: 26,
                                                                        minWidth: 0,
                                                                        px: 0.9,
                                                                        textTransform: 'none',
                                                                        '&:hover': {
                                                                            backgroundColor: palette.panelHover,
                                                                            borderColor: palette.accent,
                                                                            color: palette.text,
                                                                        },
                                                                    }}
                                                                    title={t(key)}
                                                                    variant="outlined"
                                                                >
                                                                    <Box
                                                                        component="span"
                                                                        sx={{
                                                                            display: 'block',
                                                                            overflow: 'hidden',
                                                                            textOverflow: 'ellipsis',
                                                                            whiteSpace: 'nowrap',
                                                                        }}
                                                                    >
                                                                        {t(key)}
                                                                    </Box>
                                                                </Button>
                                                            ))}
                                                        </Stack>
                                                    ) : (
                                                        <Typography
                                                            component="span"
                                                            sx={{ color: palette.subtleText, fontSize: 13 }}
                                                        >
                                                            —
                                                        </Typography>
                                                    )}
                                                </td>

                                            </tr>
                                        )
                                    })
                                )}
                            </tbody>
                        </Box>
                    </Box>
                </Box>
            )}
        </Box>
    )
}
