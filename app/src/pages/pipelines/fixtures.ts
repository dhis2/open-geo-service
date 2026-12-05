// Responses shaped as the API's models return them (pipelines/schemas.py, pipelines/form_options.py).

const SPEC = {
    id: 'rain-to-dhis2',
    name: 'Rain to DHIS2',
    workflow: {
        id: 'aggregate_by_features',
        arguments: { dataset_id: 'rain_monthly', geometries: { from_features: 'districts' }, method: 'mean' },
    },
    destination: {
        plugin: 'dhis2',
        settings: { connection: 'local', data_set: 'N63vVmt2uY0', series: [{ data_element: 'LeePHYkZwBk' }] },
    },
    delivery: { mode: 'dry_run', policy: 'on_update' },
}

export const run = {
    run_id: 'r1',
    status: 'held',
    failure: null,
    links: { self: '/pipelines/rain-to-dhis2/runs/r1', job: '/jobs/job-0001aaaa', delivery: null },
    trigger: 'manual',
    started_by: 'operator',
    started_by_name: 'Ada',
    revision: 1,
    workflow_id: 'aggregate_by_features',
    arguments: {},
    source: {},
    mode: 'dry_run',
    start: '2025-01-01',
    end: '2025-01-31',
    submitted_at: '2026-12-01T10:00:00+00:00',
    job_id: 'job-0001aaaa',
    job_status: 'finished',
    submission: 'submitted',
    submission_attempts: 0,
    delivery: 'held',
    delivery_attempts: 0,
    delivery_round: 0,
}

export const pipeline = {
    spec: SPEC,
    revision: 3,
    created_at: '2026-11-30T08:00:00+00:00',
    approved: false,
    dry_run_passed: false,
    validation: {
        valid: true,
        checked_at: '2026-12-01T09:00:00+00:00',
        export: { id: 'rain-to-dhis2', plugin: 'dhis2' },
        labels: { data_set: { N63vVmt2uY0: 'OGS test' }, 'series.data_element': { LeePHYkZwBk: 'Rainfall total' } },
        checks: [
            { id: 'workflow', status: 'pass', message: "'aggregate_by_features' with 3 bound argument(s)" },
            { id: 'schedule', status: 'skip', message: "'rain_monthly' has no sync schedule" },
        ],
    },
    dry_run: {
        ran_at: '2026-12-01T09:30:00+00:00',
        start: '2025-01-01',
        end: '2025-01-31',
        values: 4,
        periods: ['202501'],
        sample: [{ orgUnit: { value: 'ImspTQPwCqd', label: 'Bo' }, value: '12.5' }],
        report: { outcome: 'dry_run', submitted: 4, imported: 0, updated: 4, ignored: 0, conflicts: [] },
        rendered_only: false,
        error: null,
        withheld: false,
    },
    events: { skipped: [], skipped_discarded: 0 },
    skipped_kept: 50,
    trigger: { policy: 'on_update', datasets: ['rain_monthly'] },
    inputs: [
        {
            kind: 'dataset',
            id: 'rain_monthly',
            name: 'Rain, monthly',
            parameter: 'dataset_id',
            href: '/datasets/rain_monthly',
        },
        { kind: 'features', id: 'districts', name: 'Districts', parameter: 'geometries', href: '/features/districts' },
    ],
    workflow: {
        id: 'aggregate_by_features',
        title: 'Aggregate',
        arguments: SPEC.workflow.arguments,
        interval_parameter: 'temporal_extent',
        href: '/process_graphs/aggregate_by_features',
    },
    destination: {
        plugin: 'dhis2',
        title: 'DHIS2',
        settings: [
            { name: 'connection', title: 'Connection', value: 'local' },
            { name: 'data_set', title: 'Data set', value: 'N63vVmt2uY0', label: 'OGS test' },
        ],
    },
    latest_run: run,
    links: { self: '/pipelines/rain-to-dhis2', runs: '/pipelines/rain-to-dhis2/runs' },
}

export const datasets = {
    items: [
        {
            dataset_id: 'rain_monthly',
            dataset_name: 'Rain, monthly',
            itemType: 'coverage',
            period_type: 'monthly',
            extent: { temporal: { start: '2025-01', end: '2025-02' } },
            publication: { status: 'published' },
        },
    ],
}

const lookup = (name: string, title: string, lookupName: string, required: boolean) => ({
    name,
    title,
    description: '',
    required,
    kind: 'string',
    widget: 'lookup',
    lookup: lookupName,
    enum: [],
    options: [],
})

export const choices = {
    workflows: [
        {
            id: 'aggregate_by_features',
            summary: 'Aggregate a GeoZarr dataset by features',
            fields: [
                {
                    name: 'temporal_extent',
                    kind: 'interval',
                    value_kind: 'string',
                    item_type: 'coverage',
                    required: true,
                },
                {
                    name: 'dataset_id',
                    kind: 'dataset',
                    value_kind: 'string',
                    description: 'The dataset to aggregate',
                    item_type: 'coverage',
                    required: true,
                },
                { name: 'geometries', kind: 'features', value_kind: 'string', item_type: 'coverage', required: true },
                {
                    name: 'method',
                    kind: 'enum',
                    value_kind: 'string',
                    enum: ['mean', 'sum'],
                    default: 'mean',
                    item_type: 'coverage',
                    required: false,
                },
            ],
        },
    ],
    default_workflow: 'aggregate_by_features',
    destinations: [
        {
            id: 'dhis2',
            format: 'dhis2-json',
            form: {
                title: 'DHIS2',
                description: '',
                sections: [
                    {
                        title: 'Target',
                        fields: [
                            {
                                name: 'connection',
                                title: 'Connection',
                                required: true,
                                kind: 'string',
                                widget: 'select',
                                enum: ['local'],
                                options: [{ value: 'local', label: 'Local DHIS2' }],
                            },
                            lookup('data_set', 'Data set', 'data_sets', true),
                        ],
                    },
                    {
                        title: 'Series mapping',
                        fields: [
                            {
                                name: 'series',
                                title: 'Series',
                                required: true,
                                kind: 'rows',
                                widget: 'rows',
                                columns: [lookup('data_element', 'Data element', 'data_elements', true)],
                            },
                        ],
                    },
                ],
            },
        },
    ],
    datasets: [
        {
            id: 'rain_monthly',
            name: 'Rain, monthly',
            cadence: 'monthly',
            coverage: { start: '2025-01', end: '2025-02' },
            item_type: 'coverage',
        },
    ],
    collections: [{ id: 'districts', name: 'Districts', feature_count: 2, geometry_types: ['Polygon'] }],
}

/** A small diagram as the server draws it: a dataset updating the pipeline's workflow. */
export const svg =
    '<svg class="automation-graph"><defs><marker id="ag-arrow-lit-x"></marker></defs>' +
    '<path class="ag-edge ag-edge-updates" data-source="dataset:rain_monthly" data-target="workflow:pipeline:x" marker-end="url(#a)"/>' +
    '<a href="/datasets/rain_monthly"><g class="ag-node ag-node-dataset" data-id="dataset:rain_monthly"><text>Rain, monthly</text></g></a>' +
    '<g class="ag-node ag-node-workflow" data-id="workflow:pipeline:x"><text>Aggregate</text></g></svg>'
