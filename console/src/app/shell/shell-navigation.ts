export const shellNavigationItems = [
    {
        segment: 'dashboard',
        pageKey: 'dashboard',
    },
    {
        segment: 'applications',
        pageKey: 'applications',
    },
    {
        segment: 'myapps',
        pageKey: 'myApps',
    },
    {
        segment: 'ai',
        pageKey: 'ai',
    },
    {
        segment: 'databases',
        pageKey: 'databases',
    },
    {
        segment: 'cronjob',
        pageKey: 'scheduledTasks',
    },
    {
        segment: 'containers',
        pageKey: 'containers',
    },
    {
        segment: 'gateway',
        pageKey: 'gateway',
    },
    {
        segment: 'repository',
        pageKey: 'repository',
    },
    {
        segment: 'terminal',
        pageKey: 'terminal',
    },
    {
        segment: 'services',
        pageKey: 'services',
    },
    {
        segment: 'logs',
        pageKey: 'logs',
    },
    {
        segment: 'users',
        pageKey: 'users',
    },
    {
        segment: 'settings',
        pageKey: 'settings',
    },
] as const

export type ShellPageKey = (typeof shellNavigationItems)[number]['pageKey']