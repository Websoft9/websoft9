import { expect, test } from '@playwright/test'

import { getAppStoreInstallDistributions, getDefaultAppStoreInstallVersion } from '../../src/features/app-store/app-store-model'

test('install versions sort by numeric segments and put latest last', () => {
    const versions = ['latest', 'lts', '3.9', '3.10-rc2', '3.10-rc10', '3.10', 'v10.0']
    expect(getAppStoreInstallDistributions({ distribution: [{ key: 'community', value: versions }] })[0].versions)
        .toEqual(['v10.0', '3.10', '3.10-rc10', '3.10-rc2', '3.9', 'lts', 'latest'])
    expect(getDefaultAppStoreInstallVersion(['latest', '2.9', '3-core'])).toBe('3-core')
    expect(getDefaultAppStoreInstallVersion(['latest', 'lts'])).toBe('lts')
    expect(getDefaultAppStoreInstallVersion(['latest'])).toBe('latest')
})