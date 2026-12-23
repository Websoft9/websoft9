import type { AppDatabaseComponent, AppDatabaseTool } from './use-app-databases'

/**
 * Pure view-model for the "Data → Database" table.
 *
 * The API returns one component per declared database instance. The flat table
 * (`方案 A`) shows one line per usable connection, so the component is flattened
 * here and every value stays as the backend resolved it: unknown values are
 * `null`, never a placeholder.
 */

export type AppDatabaseRow = {
    key: string
    componentId: string
    driver: string
    mode: AppDatabaseComponent['mode']
    host: string | null
    port: number | null
    names: string[]
    user: string | null
    usage: string[]
    password: string | null
    auth: AppDatabaseComponent['auth']
    tools: AppDatabaseTool[]
    /** True for the first row of a component; its host and names span the whole group. */
    groupStart: boolean
    groupSize: number
    typeSpan: number
    portSpan: number
    toolsSpan: number
}

const driverLabels: Record<string, string> = {
    mysql: 'MySQL',
    mariadb: 'MariaDB',
    postgresql: 'PostgreSQL',
    mongodb: 'MongoDB',
    redis: 'Redis',
    clickhouse: 'ClickHouse',
    couchdb: 'CouchDB',
    elasticsearch: 'Elasticsearch',
    opensearch: 'OpenSearch',
    meilisearch: 'Meilisearch',
    chroma: 'Chroma',
    weaviate: 'Weaviate',
    solr: 'Solr',
    external: 'External database',
}

const roleKeys: Record<string, string> = {
    application: 'myAppsDetailPage.tabs.database.roles.application',
    initialization: 'myAppsDetailPage.tabs.database.roles.initialization',
    administration: 'myAppsDetailPage.tabs.database.roles.administration',
}

export function formatDatabaseTypeLabel(driver: string) {
    return driverLabels[driver] ?? driver
}

/**
 * Redis has no database names, only numbered logical databases (`db 0`,
 * `db 1`). Without the prefix a bare `0` reads like a broken cell.
 */
export function formatDatabaseNames(driver: string, names: string[]) {
    return driver === 'redis' ? names.map((name) => `db ${name}`) : names
}

/**
 * Account roles are optional metadata. When the declaration omits them there is
 * nothing to show, so the caller renders no second line at all instead of
 * filling the cell with "not declared".
 */
export function formatDatabaseRoles(usage: string[], t: (key: string, options?: Record<string, unknown>) => string) {
    const labels = usage.map((value) => roleKeys[value] ? t(roleKeys[value]) : value).filter(Boolean)
    return labels.join(' / ')
}

/**
 * One row per account. A component without accounts still gets a row so its
 * address and database names remain visible; the password cell then explains
 * whether the instance has no authentication or the accounts are unknown.
 */
export function buildDatabaseRows(components: AppDatabaseComponent[]): AppDatabaseRow[] {
    const groups = new Map<string, AppDatabaseRow[]>()

    for (const component of components) {
        const groupKey = JSON.stringify([component.driver, component.mode])
        const rows = groups.get(groupKey) ?? []
        groups.set(groupKey, rows)

        const base = {
            componentId: component.id,
            driver: component.driver,
            mode: component.mode,
            host: component.host,
            port: component.port,
            names: component.names,
            auth: component.auth,
            tools: component.tools,
        }

        const accounts = component.accounts.length === 0 ? [null] : component.accounts
        accounts.forEach((account, index) => {
            rows.push({
                ...base,
                key: account ? `${component.id}-${account.user}` : `${component.id}-none`,
                // Nothing is known about the credentials when the source does not
                // resolve, so the cells stay empty instead of naming a default.
                user: component.auth === 'unknown' ? null : (account?.user ?? null),
                usage: component.auth === 'unknown' ? [] : (account?.usage ?? []),
                password: component.auth === 'unknown' ? null : (account?.password ?? null),
                groupStart: index === 0,
                groupSize: accounts.length,
                typeSpan: 0,
                portSpan: 0,
                toolsSpan: 0,
            })
        })
    }

    return Array.from(groups.values()).flatMap((rows) => {
        rows[0].typeSpan = rows.length
        spanSharedCells(rows, 'portSpan', (row) => row.port)
        spanSharedCells(rows, 'toolsSpan', (row) => JSON.stringify(
            row.tools.map((tool) => JSON.stringify([tool.app_key, tool.label])).sort(),
        ))
        return rows
    })
}

function spanSharedCells(
    rows: AppDatabaseRow[],
    column: 'portSpan' | 'toolsSpan',
    getValue: (row: AppDatabaseRow) => string | number | null,
) {
    let start = 0
    let value = getValue(rows[start])
    for (let index = 1; index < rows.length; index += 1) {
        const nextValue = getValue(rows[index])
        if (nextValue === value) continue
        rows[start][column] = index - start
        start = index
        value = nextValue
    }
    rows[start][column] = rows.length - start
}
