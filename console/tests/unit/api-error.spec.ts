import { expect, test } from '@playwright/test'

import { i18n } from '../../src/shared/i18n/i18n'
import { resolveApiErrorMessage } from '../../src/shared/lib/api-error'

test('DISK_FULL maps to a localized message', async () => {
    await i18n.changeLanguage('en')
    expect(resolveApiErrorMessage({ code: 'DISK_FULL', details: 'no space left on device' }, 'fallback'))
        .toBe('Insufficient disk space. Free up disk space and try again.')

    await i18n.changeLanguage('zh-CN')
    expect(resolveApiErrorMessage({ code: 'DISK_FULL', details: 'no space left on device' }, 'fallback'))
        .toBe('磁盘空间不足，请清理磁盘空间后重试。')
})

test('other API errors keep their original details', () => {
    expect(resolveApiErrorMessage({ code: 'OTHER', details: 'container is paused' }, 'fallback'))
        .toBe('container is paused')
    expect(resolveApiErrorMessage({ message: 'Invalid Request' }, 'fallback')).toBe('Invalid Request')
    expect(resolveApiErrorMessage(null, 'fallback')).toBe('fallback')
})
