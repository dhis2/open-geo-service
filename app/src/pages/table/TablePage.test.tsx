import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const published = { status: 'published', published_at: '2026-09-01T07:58:03Z' }

function dataset(id: string, itemType: string, stac: boolean) {
    return {
        dataset_id: id,
        dataset_name: id.replace('_', ' '),
        itemType,
        publication: stac ? published : { status: 'unpublished' },
        links: stac ? [{ rel: 'stac', href: `/stac/${itemType}s/${id}/collection.json` }] : [],
    }
}

// The files the page offers, by name, as the reader would save them.
function downloads(): Map<string, Blob> {
    const saved = new Map<string, Blob>()
    onTestFinished(() => void vi.restoreAllMocks())
    let blob: Blob | undefined
    vi.spyOn(URL, 'createObjectURL').mockImplementation((made) => {
        blob = made as Blob
        return 'blob:download'
    })
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
        saved.set(this.download, blob!)
    })
    return saved
}

// The map viewer's per-class table, described in standard fields: its key columns as datacube
// dimensions, its value column a `data` variable, and the feature collection its rows report on.
const coverByDistrict = {
    links: [{ rel: 'related', href: '../../vectors/districts/collection.json' }],
    'table:columns': [
        { name: 'area' },
        { name: 'district' },
        { name: 'month', type: 'date32[day]' },
        { name: 'class', type: 'int64' },
        { name: 'share', unit: '%' },
    ],
    'table:primary_key': ['area', 'district', 'month', 'class'],
    'table:primary_datetime': 'month',
    'cube:dimensions': {
        district: { type: 'geometry', bbox: [-12, 7, -11, 8] },
        month: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', '2024-02-01T00:00:00Z'], step: 'P1M' },
        area: { type: 'other', values: ['districts'] },
        class: { type: 'other', values: [10, 12] },
    },
    'cube:variables': { share: { type: 'data', unit: '%' } },
}

test("lists a published table's rows from its file, and sorts them by a column", async () => {
    // The map viewer's per-class fixture, as GeoService writes it (zstd): shares of 20, 60, 80 and 30 %.
    const file = readFileSync('src/test/cover_by_district.parquet')
    const requests = renderApp('/table?dataset=cover_by_district', {
        ...FRAME,
        'GET /datasets': {
            items: [
                dataset('cover_by_district', 'table', true),
                dataset('districts', 'feature', true),
                dataset('draft_table', 'table', false),
                dataset('chirps3_monthly', 'coverage', true),
            ],
        },
        'GET /stac/tables/cover_by_district/collection.json': {
            // The rows are read from the collection's data asset, named relative to it.
            assets: { data: { href: './20260901T075803Z-1.parquet' } },
            ...coverByDistrict,
        },
        'GET /stac/tables/cover_by_district/20260901T075803Z-1.parquet': () => new Response(file),
        'GET /features/districts/names': { names: { D1: 'Bo', D2: 'Kenema' } },
    })
    // Only published tables and feature collections have a file to read.
    const select = await screen.findByLabelText('Dataset')
    await waitFor(() =>
        expect(
            within(select)
                .getAllByRole('option')
                .map((option) => option.textContent),
        ).toEqual(['Select dataset...', 'cover by_district', 'districts']),
    )
    expect(screen.getByText('About this dataset').getAttribute('href')).toBe('/datasets/cover_by_district')

    // The period is named beside its first day, and the value is headed by its unit; each
    // heading is its label followed by HighTable's sort and menu controls.
    await screen.findByRole('grid')
    const labels = () =>
        within(screen.getByRole('grid'))
            .getAllByRole('columnheader')
            .map((header) => header.firstChild?.textContent ?? '')
    // `area` holds one value in every row, and `month`, each period's first day, is named in
    // `period`, so both are hidden until every column is asked for.
    await waitFor(() => expect(labels()).toEqual(['district', 'period', 'class', 'share (%)']))
    const firstRow = () => within(screen.getByRole('grid')).getAllByRole('row')[1]!
    // Numbers are right-aligned, text is not.
    expect(firstRow().lastElementChild?.className).toMatch(/number/)
    expect(firstRow().children[1]?.className).not.toMatch(/number/)
    fireEvent.click(screen.getByLabelText('Show all columns'))
    await waitFor(() =>
        expect(
            within(screen.getByRole('grid'))
                .getAllByRole('columnheader')
                .map((header) => header.firstChild?.textContent),
        ).toEqual(['area', 'district', 'month', 'period', 'class', 'share (%)']),
    )
    const shares = () =>
        within(screen.getByRole('grid'))
            .getAllByRole('row')
            .slice(1)
            .map((row) => row.lastElementChild?.textContent)
    await waitFor(() => expect(shares()).toEqual(['20', '60', '80', '30']))
    fireEvent.click(within(screen.getByRole('grid')).getAllByRole('columnheader').at(-1)!)
    await waitFor(() => expect(shares()).toEqual(['20', '30', '60', '80']))

    // A download is what the table shows: its columns, headings and rows, in its order.
    const saved = downloads()
    fireEvent.click(screen.getByLabelText('Show all columns'))
    await waitFor(() => expect(labels()).toEqual(['district', 'period', 'class', 'share (%)']))
    fireEvent.click(screen.getByText('Download CSV'))
    await waitFor(() => expect(saved.has('cover_by_district.csv')).toBe(true))
    expect(await saved.get('cover_by_district.csv')!.text()).toBe(
        'district,period,class,share (%)\r\n' +
            'D1,2024-01,10,20\r\nD1,2024-02,10,30\r\nD2,2024-01,10,60\r\nD1,2024-01,12,80\r\n',
    )
    expect(screen.queryByText('Download GeoJSON')).toBeNull()
    expect(requests.map(({ call }) => call)).toContain('GET /stac/tables/cover_by_district/20260901T075803Z-1.parquet')

    // Narrowed to one feature, named as its collection names it, then to one period of it: D1's
    // rows are 20 and 80 % in January and 30 % in February.
    const feature = screen.getByLabelText('Feature')
    await waitFor(() =>
        expect(
            within(feature)
                .getAllByRole('option')
                .map((option) => option.textContent),
        ).toEqual(['All features', 'Bo', 'Kenema']),
    )
    expect(screen.getByText('4 rows')).toBeTruthy()
    fireEvent.change(feature, { target: { value: 'D1' } })
    expect(await screen.findByText('3 of 4 rows')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: '2024-02' } })
    expect(await screen.findByText('1 of 4 rows')).toBeTruthy()
    await waitFor(() => expect(shares()).toEqual(['30']))
    fireEvent.click(screen.getByText('Download CSV'))
    await waitFor(() => expect(saved.has('cover_by_district_D1_2024-02.csv')).toBe(true))
    expect(await saved.get('cover_by_district_D1_2024-02.csv')!.text()).toBe(
        'district,period,class,share (%)\r\nD1,2024-02,10,30\r\n',
    )

    // Clearing the choice asks for one.
    fireEvent.change(select, { target: { value: '' } })
    expect(await screen.findByText('Select a table or feature collection to list its rows.')).toBeTruthy()
})

test('opens narrowed to the feature and period its address names', async () => {
    const file = readFileSync('src/test/cover_by_district.parquet')
    renderApp('/table?dataset=cover_by_district&feature=D1&period=2024-01', {
        ...FRAME,
        'GET /datasets': { items: [dataset('cover_by_district', 'table', true)] },
        'GET /stac/tables/cover_by_district/collection.json': {
            assets: { data: { href: './20260901T075803Z-1.parquet' } },
            // What the collection says of a column wins over what the rows say: `class` holds two
            // values, but as an auxiliary variable it describes a value rather than telling rows apart.
            ...coverByDistrict,
            'cube:dimensions': { ...coverByDistrict['cube:dimensions'], class: undefined },
            'cube:variables': { ...coverByDistrict['cube:variables'], class: { type: 'auxiliary' } },
        },
        'GET /stac/tables/cover_by_district/20260901T075803Z-1.parquet': () => new Response(file),
    })
    // Without names from the collection, a feature is offered by its id.
    expect(await screen.findByText('2 of 4 rows')).toBeTruthy()
    expect((screen.getByLabelText('Feature') as HTMLSelectElement).value).toBe('D1')
    expect((screen.getByLabelText('Period') as HTMLSelectElement).value).toBe('2024-01')
    const grid = await screen.findByRole('grid')
    await waitFor(() =>
        expect(
            within(grid)
                .getAllByRole('columnheader')
                .map((header) => header.firstChild?.textContent),
        ).toEqual(['district', 'period', 'share (%)']),
    )

    // A sort on a column hidden again is dropped, so the table and its download still read.
    const saved = downloads()
    fireEvent.click(screen.getByLabelText('Show all columns'))
    const headers = () => within(screen.getByRole('grid')).getAllByRole('columnheader')
    await waitFor(() => expect(headers().map((header) => header.firstChild?.textContent)).toContain('class'))
    fireEvent.click(headers().find((header) => header.firstChild?.textContent === 'class')!)
    fireEvent.click(screen.getByLabelText('Show all columns'))
    await waitFor(() => expect(headers()).toHaveLength(3))
    fireEvent.click(screen.getByText('Download CSV'))
    await waitFor(() => expect(saved.has('cover_by_district_D1_2024-01.csv')).toBe(true))
    expect(await saved.get('cover_by_district_D1_2024-01.csv')!.text()).toBe(
        'district,period,share (%)\r\nD1,2024-01,20\r\nD1,2024-01,80\r\n',
    )
})

test("downloads a feature collection's rows as GeoJSON, with their geometries", async () => {
    const file = readFileSync('../tests/fixtures/published-catalog/portolan/districts/districts.parquet')
    // A feature and period in the address that the rows do not hold, as from a table's link, are
    // ignored: a feature collection is not narrowed by feature, and holds no periods.
    renderApp('/table?dataset=districts&feature=D1&period=2024-13', {
        ...FRAME,
        'GET /datasets': { items: [dataset('districts', 'feature', true)] },
        'GET /stac/features/districts/collection.json': {
            assets: { data: { href: './districts.parquet' } },
            'table:columns': [{ name: 'id' }, { name: 'name' }],
            'table:primary_geometry': 'geometry',
        },
        'GET /stac/features/districts/districts.parquet': () => new Response(file),
    })
    const saved = downloads()
    // `level` is 2 in both rows, so it is hidden, and left out of the file too. The file's
    // bounding box column is each feature's GeoJSON `bbox`, not a property.
    fireEvent.click(await screen.findByText('Download GeoJSON'))
    await waitFor(() => expect(saved.has('districts.geojson')).toBe(true))
    const collection = JSON.parse(await saved.get('districts.geojson')!.text()) as {
        features: { bbox: number[]; geometry: { type: string; coordinates: number[][][] }; properties: object }[]
    }
    expect(collection.features.map((feature) => feature.properties)).toEqual([
        { id: 'D1', name: 'Bo' },
        { id: 'D2', name: 'Kenema' },
    ])
    expect(collection.features[0]!.bbox).toEqual([-12, 7.5, -11.5, 8])
    expect(collection.features[0]!.geometry.type).toBe('Polygon')
    expect(collection.features[0]!.geometry.coordinates[0]).toContainEqual([-12, 7.5])
})

test('says why a dataset it cannot list is not shown', async () => {
    renderApp('/table?dataset=draft_table', {
        ...FRAME,
        'GET /datasets': { items: [dataset('draft_table', 'table', false)] },
    })
    expect(
        await screen.findByText('Dataset "draft_table" is not a published table or feature collection.'),
    ).toBeTruthy()
})
