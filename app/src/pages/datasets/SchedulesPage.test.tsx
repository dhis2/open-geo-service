import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { scheduleDescription, type Timing } from './dataset'

const schedule = (datasetId: string, fields: Record<string, unknown> = {}) => ({
    schedule_id: `sync:${datasetId}`,
    kind: 'sync',
    dataset_id: datasetId,
    cron: '0 6 * * *',
    timezone: 'UTC',
    publish: true,
    max_attempts: 3,
    enabled: true,
    registered: true,
    next_check: '2026-12-06T06:00:00Z',
    links: { self: `/schedules/sync/${datasetId}`, dataset: `/datasets/${datasetId}` },
    timing: { frequency: 'daily', check_time: '06:00', weekday: 'mon', month_day: 5 },
    ...fields,
})

const routes = {
    ...FRAME,
    'GET /schedules': {
        enabled: true,
        running: true,
        timezone: 'UTC',
        schedules: [
            schedule('chirps3_monthly', {
                last_check: '2026-12-05T06:00:00Z',
                last_outcome: 'submitted',
                last_job_id: 'job-7',
            }),
            schedule('gone', {
                cron: '*/30 * * * *',
                timing: null,
                enabled: false,
                max_attempts: 1,
                publish: false,
            }),
        ],
    },
    'GET /datasets': {
        items: [
            {
                dataset_id: 'chirps3_monthly',
                dataset_name: 'Precipitation (CHIRPS3, monthly)',
                itemType: 'coverage',
                extent: {},
                publication: { status: 'published' },
            },
        ],
    },
}

test('lists every schedule with its run in words, its dataset and its state', async () => {
    renderApp('/schedules', routes)
    const link = await screen.findByText('Precipitation (CHIRPS3, monthly)')
    expect(link.closest('a')?.getAttribute('href')).toBe('/datasets/chirps3_monthly')
    expect(screen.getByText('2 schedules')).toBeTruthy()
    expect(screen.getByText('Scheduler running')).toBeTruthy()
    // A tab of Datasets, so the menu marks Datasets.
    expect(screen.getByRole('link', { name: 'Datasets' }).getAttribute('aria-current')).toBe('page')
    expect(screen.getByRole('tab', { name: 'Schedules' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('Every day at 06:00 (UTC)')).toBeTruthy()
    const at = (timing: Record<string, unknown>) =>
        scheduleDescription({
            timezone: 'UTC',
            timing: { check_time: '07:30', weekday: 'fri', month_day: 12, ...timing } as Timing,
        })
    expect(at({ frequency: 'weekly' })).toBe('Every Friday at 07:30 (UTC)')
    expect(at({ frequency: 'monthly' })).toBe('Day 12 of every month at 07:30 (UTC)')
    // A custom cron has no words, so it is shown as it is.
    expect(screen.getByText('*/30 * * * *')).toBeTruthy()
    expect(screen.getByText('This dataset is no longer on the instance.')).toBeTruthy()
    expect(screen.getByText('Do not publish after sync; up to 1 attempt')).toBeTruthy()
    expect(screen.getByText('Paused')).toBeTruthy()
    expect(screen.getByText('view job').getAttribute('href')).toBe('/ingestions/jobs/job-7')
    expect(screen.getByText('Edit').closest('a')?.getAttribute('href')).toBe('/datasets/chirps3_monthly#schedule')
})

test('resumes and deletes a schedule through its routes', async () => {
    const requests = renderApp('/schedules', {
        ...routes,
        'POST /schedules/sync/gone/resume': schedule('gone'),
        'DELETE /schedules/sync/gone': new Response(null, { status: 204 }),
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(requests.some((r) => r.call === 'POST /schedules/sync/gone/resume')).toBe(true))

    fireEvent.click(screen.getAllByRole('button', { name: 'Delete' })[1]!)
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete schedule' }))
    await waitFor(() => expect(requests.some((r) => r.call === 'DELETE /schedules/sync/gone')).toBe(true))
})

test('says the clock is off, and offers the datasets when there are no schedules', async () => {
    renderApp('/schedules', {
        ...routes,
        'GET /schedules': { enabled: false, running: false, timezone: 'UTC', schedules: [] },
    })
    expect(await screen.findByText('No schedules yet')).toBeTruthy()
    expect(screen.getByText('Scheduler off')).toBeTruthy()
    expect(screen.getByText('Automatic checks are off')).toBeTruthy()
})
