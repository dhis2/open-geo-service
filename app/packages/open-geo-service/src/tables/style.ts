import type { DimensionState } from '../rasters/dimensions.js'
import { valueScale, type LegendStyle } from '../rasters/style.js'
import type { ReadOptions } from '../catalog.js'
import type { Collection } from '../stac.js'
import { columnMeanings, type Row } from './columns.js'
import {
    choicesOf,
    classNames,
    onFirstCollection,
    periodsOf,
    valueRange,
    valuesByFeature,
    sourceRasters,
    valueUnit,
    type Selection,
} from './values.js'

/** What colouring a table's features for the steps chosen takes. */
export type TableValues = {
    /** Each feature's value, by its id. */
    byFeature: Map<string, number>
    /** The lowest and highest value over every period, so a colour means the same value in each. */
    range: [number, number]
    units: string
    colour: (value: number) => string
    /** A feature's colour by its id, as a CSS colour; null for a feature without a value. */
    colourOf: (featureId: string) => string | null
    legend: LegendStyle
}

/** How a table colours the feature collection its rows report on. */
export type TableStyle = {
    /** The id of the feature collection the rows report on. */
    collection: string
    /** The controls a reader steps through: a period slider, and a dropdown per other choice. */
    dimensions: DimensionState[]
    values: (states: DimensionState[]) => TableValues
}

/**
 * How to draw a table over the features it reports on: each feature coloured by its value for one
 * period, with a slider over the periods (none for a table with no period, whose values are drawn
 * as one period) and a dropdown for each other choice its rows hold (the value column, a class).
 * A class reads by its name, from the rasters the table was computed from, which are read only
 * for a table with a choice. Null when no row can be drawn.
 */
export async function tableStyle(
    collection: Collection,
    all: Row[],
    options?: ReadOptions,
): Promise<TableStyle | null> {
    const meanings = columnMeanings(collection)
    const { collection: reportsOn, rows } = onFirstCollection(all, meanings)
    if (!rows.length || reportsOn === null) {
        return null
    }
    const periods = periodsOf(rows, meanings)
    const values = meanings.values
    const choices = choicesOf(rows, meanings)
    const names = choices.length ? classNames(await sourceRasters(collection, options)) : new Map<string, string>()
    const dropdown = (key: string, label: string, steps: (string | number)[]): DimensionState => ({
        key,
        label,
        steps,
        control: 'dropdown',
        count: steps.length,
        index: 0,
    })
    const dimensions: DimensionState[] = [
        ...(periods.length
            ? [
                  {
                      key: 'period',
                      label: 'Period',
                      steps: periods.map((period) => period.label),
                      control: 'slider' as const,
                      count: periods.length,
                      index: periods.length - 1,
                  },
              ]
            : []),
        ...(values.length > 1 ? [dropdown('value', 'Value', values)] : []),
        ...choices.map((choice) =>
            dropdown(
                `choice:${choice.column}`,
                columnLabel(choice.column),
                choice.values.map((v) =>
                    v === null ? '(none)' : (names.get(String(v)) ?? (typeof v === 'number' ? v : String(v))),
                ),
            ),
        ),
    ]
    const selectionOf = (states: DimensionState[]): Selection => {
        const at = (key: string) => states.find((state) => state.key === key)?.index ?? 0
        return {
            period: periods[at('period')]?.start ?? null,
            value: values[at('value')] ?? '',
            choices: Object.fromEntries(
                choices.map((choice) => [choice.column, choice.values[at(`choice:${choice.column}`)] ?? null]),
            ),
        }
    }
    // Its colours, decided by GeoService once for every client: its source raster's, or viridis.
    const colours = Object.values(collection.renders?.default?.colormap ?? {})
    return {
        collection: String(reportsOn),
        dimensions,
        values: (states) => {
            const selection = selectionOf(states)
            const range = valueRange(rows, selection) ?? [0, 1]
            const units = valueUnit(collection, rows, meanings, selection.value)
            const scale = valueScale(colours, range)
            const byFeature = valuesByFeature(rows, meanings, selection)
            const colour = (value: number) => scale(value).hex()
            return {
                byFeature,
                range,
                units,
                colour,
                colourOf: (featureId) => {
                    const value = byFeature.get(featureId)
                    return value === undefined ? null : colour(value)
                },
                legend: { colormap: scale.colors(32), clim: range, classes: [], classColours: [], units },
            }
        },
    }
}

function columnLabel(name: string): string {
    return name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, ' ')
}
