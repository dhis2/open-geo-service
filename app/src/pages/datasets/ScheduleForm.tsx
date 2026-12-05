import { zodResolver } from '@hookform/resolvers/zod'
import { Button, CheckboxField, InputField, NoticeBox, SingleSelectField, SingleSelectOption } from '@dhis2/ui'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { z } from 'zod'
import { api, ApiError, unwrap } from '../../api/client'
import { capitalise } from '../../format'
import type { Dataset, Schedule, Timing } from './dataset'
import styles from './Schedules.module.css'

const FREQUENCIES = [
    { value: 'daily', label: 'Every day' },
    { value: 'weekly', label: 'Every week' },
    { value: 'monthly', label: 'Every month' },
    { value: 'custom', label: 'Custom (advanced)' },
]

const WEEKDAYS: [Timing['weekday'], string][] = [
    ['mon', 'Monday'],
    ['tue', 'Tuesday'],
    ['wed', 'Wednesday'],
    ['thu', 'Thursday'],
    ['fri', 'Friday'],
    ['sat', 'Saturday'],
    ['sun', 'Sunday'],
]

// The form keeps every field as text, as its inputs give it; the server turns the simple
// choices into a cron expression (`timing`) and checks them again.
const schema = z
    .object({
        frequency: z.enum(['daily', 'weekly', 'monthly', 'custom']),
        check_time: z.string(),
        weekday: z.enum(['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']),
        month_day: z.string(),
        cron: z.string(),
        max_attempts: z.string().regex(/^[1-9]\d*$/, 'At least 1'),
        enabled: z.boolean(),
    })
    .superRefine((values, context) => {
        if (values.frequency === 'custom' && !values.cron.trim()) {
            context.addIssue({ code: 'custom', path: ['cron'], message: 'Enter a five-field cron expression' })
        }
        if (values.frequency !== 'custom' && !/^\d{2}:\d{2}$/.test(values.check_time)) {
            context.addIssue({ code: 'custom', path: ['check_time'], message: 'Enter a time as HH:MM' })
        }
        const day = Number(values.month_day)
        if (values.frequency === 'monthly' && !(Number.isInteger(day) && day >= 1 && day <= 28)) {
            context.addIssue({ code: 'custom', path: ['month_day'], message: 'Choose a day from 1 to 28' })
        }
    })

type Values = z.infer<typeof schema>

/**
 * Sets up or edits a dataset's sync schedule. A new schedule starts from the server's
 * suggestion for the dataset's period type; an edit from the stored schedule, as the simple
 * choices when they can say it and as its cron expression otherwise.
 */
export function ScheduleForm({
    dataset,
    stored,
    timezone,
    onDone,
}: {
    dataset: Dataset
    stored: Schedule | undefined
    timezone: string
    onDone?: () => void
}) {
    const suggestion = useQuery({
        queryKey: ['schedule-suggestion', dataset.dataset_id],
        queryFn: () =>
            unwrap(
                api.GET('/schedules/sync/{dataset_id}/suggestion', {
                    params: { path: { dataset_id: dataset.dataset_id } },
                }),
            ),
        staleTime: Infinity,
    })
    if (suggestion.isPending) {
        return null
    }
    // Without a suggestion the form still works, from a daily check.
    const suggested = suggestion.data ?? { frequency: 'daily', check_time: '06:00', weekday: 'mon', month_day: 5 }
    return <Editor dataset={dataset} stored={stored} timezone={timezone} suggested={suggested} onDone={onDone} />
}

function Editor({
    dataset,
    stored,
    timezone,
    suggested,
    onDone,
}: {
    dataset: Dataset
    stored: Schedule | undefined
    timezone: string
    suggested: Timing
    onDone?: () => void
}) {
    const queryClient = useQueryClient()
    const published = dataset.publication.status === 'published'
    const timing = stored ? stored.timing : suggested
    const defaults: Values = {
        frequency: timing?.frequency ?? 'custom',
        check_time: timing?.check_time ?? suggested.check_time,
        weekday: timing?.weekday ?? suggested.weekday,
        month_day: String(timing?.month_day ?? suggested.month_day),
        cron: stored?.cron ?? '',
        max_attempts: String(stored?.max_attempts ?? 3),
        enabled: stored?.enabled ?? true,
    }
    const { control, handleSubmit, reset } = useForm<Values>({
        resolver: zodResolver(schema),
        defaultValues: defaults,
    })
    const frequency = useWatch({ control, name: 'frequency' })
    const save = useMutation({
        mutationFn: async (values: Values) => {
            const when =
                values.frequency === 'custom'
                    ? { cron: values.cron.trim() }
                    : {
                          timing: {
                              frequency: values.frequency,
                              check_time: values.check_time,
                              weekday: values.weekday,
                              month_day: Number(values.month_day),
                          },
                      }
            const settings = { ...when, max_attempts: Number(values.max_attempts), enabled: values.enabled }
            const { response, error } = stored
                ? await api.PUT('/schedules/sync/{dataset_id}', {
                      params: { path: { dataset_id: dataset.dataset_id } },
                      body: settings,
                  })
                : // A new schedule keeps the dataset as published as it is now; an edit never
                  // changes the saved publication setting.
                  await api.POST('/schedules/sync', {
                      body: { dataset_id: dataset.dataset_id, ...settings, publish: published },
                  })
            if (!response.ok) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: () => onDone?.(),
        // A 409 can mean the schedule was saved but the clock could not apply it.
        onSettled: () => void queryClient.invalidateQueries({ queryKey: ['schedules'] }),
    })

    const text = (name: 'check_time' | 'month_day' | 'cron' | 'max_attempts', props: Record<string, unknown>) => (
        <Controller
            name={name}
            control={control}
            render={({ field, fieldState }) => (
                <InputField
                    name={name}
                    value={field.value}
                    onChange={({ value }) => field.onChange(value ?? '')}
                    onBlur={() => field.onBlur()}
                    error={Boolean(fieldState.error)}
                    validationText={fieldState.error?.message}
                    {...props}
                />
            )}
        />
    )

    return (
        <form onSubmit={handleSubmit((values) => save.mutate(values))} noValidate>
            <div className={styles.formGrid}>
                <Controller
                    name="frequency"
                    control={control}
                    render={({ field }) => (
                        <SingleSelectField
                            label="How often to check"
                            selected={field.value}
                            onChange={({ selected }) => field.onChange(selected)}
                            helpText={`Suggested starting point for ${dataset.period_type ?? ''} data: ${suggested.frequency}. This is a check interval, not the source's publication schedule.`}
                        >
                            {FREQUENCIES.map((option) => (
                                <SingleSelectOption key={option.value} value={option.value} label={option.label} />
                            ))}
                        </SingleSelectField>
                    )}
                />
                {frequency !== 'custom' && text('check_time', { label: `Check time (${timezone})`, type: 'time' })}
                {frequency === 'weekly' && (
                    <Controller
                        name="weekday"
                        control={control}
                        render={({ field }) => (
                            <SingleSelectField
                                label="Day of the week"
                                selected={field.value}
                                onChange={({ selected }) => field.onChange(selected)}
                            >
                                {WEEKDAYS.map(([value, label]) => (
                                    <SingleSelectOption key={value} value={value} label={label} />
                                ))}
                            </SingleSelectField>
                        )}
                    />
                )}
                {frequency === 'monthly' &&
                    text('month_day', {
                        label: 'Day of the month',
                        type: 'number',
                        min: '1',
                        max: '28',
                        helpText: 'Days 1–28 occur in every month.',
                    })}
                {frequency === 'custom' &&
                    text('cron', {
                        label: 'Custom cron expression',
                        placeholder: '0 6 * * *',
                        helpText: `Minute, hour, day, month, weekday in ${timezone}.`,
                    })}
                {text('max_attempts', { label: 'Maximum sync attempts', type: 'number', min: '1' })}
            </div>
            <p className={styles.hint}>
                Choose a check time after the source normally publishes new data.{' '}
                {capitalise(dataset.period_type ?? '')} describes the data periods, not when they become available. Each
                check submits a sync job; a job with no new data finishes without changing the dataset.
            </p>
            <p className={styles.hint}>
                {stored
                    ? `This schedule ${stored.publish ? 'publishes after sync' : 'does not publish after sync'}; editing its timing will not change that setting.`
                    : `A new schedule ${published ? 'keeps this dataset published' : 'keeps this dataset unpublished'}.`}
            </p>
            <Controller
                name="enabled"
                control={control}
                render={({ field }) => (
                    <CheckboxField
                        label="Run this schedule (uncheck to save it paused)"
                        checked={field.value}
                        onChange={({ checked }) => field.onChange(checked)}
                    />
                )}
            />
            <div className={styles.actions}>
                <Button primary type="submit" disabled={save.isPending}>
                    {stored ? 'Save changes' : 'Create schedule'}
                </Button>
                {stored && (
                    <Button
                        onClick={() => {
                            reset(defaults)
                            save.reset()
                            onDone?.()
                        }}
                    >
                        Cancel
                    </Button>
                )}
            </div>
            {save.isError && (
                <NoticeBox error title="The schedule could not be saved">
                    {save.error.message}
                </NoticeBox>
            )}
        </form>
    )
}
