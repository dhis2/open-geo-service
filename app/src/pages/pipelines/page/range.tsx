import { InputField } from '@dhis2/ui'
import { useDatasets } from '../../../api/queries'
import { type Pipeline } from '../api'
import { isoDay } from '../words'

export type Range = { start: string; end: string }

/**
 * The range a run or a dry run starts with: the coverage of the first dataset the pipeline reads,
 * from its first to its last day.
 */
export function useDefaultRange(pipeline: Pipeline): Range {
    const { data } = useDatasets()
    const read = pipeline.inputs.filter((input) => input.kind === 'dataset').map((input) => input.id)
    const coverage = read
        .map((id) => data?.items?.find((item) => item.dataset_id === id)?.extent.temporal)
        .find((temporal) => temporal)
    return {
        start: coverage?.start ? isoDay(coverage.start, true) : '',
        end: coverage?.end ? isoDay(coverage.end, false) : '',
    }
}

export function RangeFields({
    start,
    end,
    setStart,
    setEnd,
    prefix,
}: {
    start: string
    end: string
    setStart: (value: string) => void
    setEnd: (value: string) => void
    prefix: string
}) {
    return (
        <>
            <InputField
                label="Start"
                name={`${prefix}-start`}
                required
                placeholder="YYYY-MM-DD"
                value={start}
                onChange={({ value }) => setStart(value ?? '')}
            />
            <InputField
                label="End"
                name={`${prefix}-end`}
                required
                placeholder="YYYY-MM-DD"
                value={end}
                onChange={({ value }) => setEnd(value ?? '')}
            />
        </>
    )
}
