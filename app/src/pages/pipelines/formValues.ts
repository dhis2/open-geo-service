import type { ParameterField, SettingField } from './api'

// The form keeps every value as its input gives it, text or a tick, and turns them into the
// pipeline's arguments and settings when it is saved: an empty field is left unbound, a
// feature collection is bound as `{"from_features": id}`, and a field the descriptors mark as
// JSON is parsed as JSON.

export type Row = Record<string, string | boolean>

export type Values = {
    id: string
    name: string
    workflow: string
    destination: string
    policy: 'on_update' | 'manual'
    // A field not filled in yet has no value.
    args: Partial<Record<string, string>>
    settings: Partial<Record<string, string | boolean>>
    rows: Record<string, Row[]>
}

/** Marks a row that was stored, so it is kept even when every value in it is empty or unticked. */
export const STORED = '__stored'

const TRUE = ['true', 'on', 'yes', '1']

function scalar(kind: string, raw: string): unknown {
    if (kind === 'integer') {
        if (!/^[+-]?\d+$/.test(raw)) throw new Error(`'${raw}' is not a whole number`)
        return Number(raw)
    }
    if (kind === 'number') {
        const value = Number(raw)
        if (Number.isNaN(value)) throw new Error(`'${raw}' is not a number`)
        return value
    }
    if (kind === 'boolean') {
        return TRUE.includes(raw.toLowerCase())
    }
    return raw
}

function json(raw: string): unknown {
    try {
        return JSON.parse(raw)
    } catch (error) {
        throw new Error(`not JSON: ${(error as Error).message}`, { cause: error })
    }
}

/** The workflow arguments the fields bind; throws naming the argument that cannot be read. */
export function toArguments(args: Values['args'], fields: ParameterField[]): Record<string, unknown> {
    const out: Record<string, unknown> = {}
    for (const field of fields) {
        const raw = (args[field.name] ?? '').trim()
        if (!raw) continue
        try {
            if (field.kind === 'features') out[field.name] = { from_features: raw }
            else if (field.kind === 'json' || field.kind === 'interval') out[field.name] = json(raw)
            else if (['integer', 'number', 'boolean', 'enum'].includes(field.kind))
                out[field.name] = scalar(field.value_kind, raw)
            else out[field.name] = raw
        } catch (error) {
            throw new Error(`workflow argument '${field.name}': ${(error as Error).message}`, { cause: error })
        }
    }
    return out
}

/** Each argument as its field shows it. */
export function fromArguments(
    argumentsBound: Record<string, unknown>,
    fields: ParameterField[],
): Record<string, string> {
    const out: Record<string, string> = {}
    for (const field of fields) {
        const value = argumentsBound[field.name]
        if (value === undefined || value === null) continue
        if (field.kind === 'features' && typeof value === 'object' && 'from_features' in value) {
            out[field.name] = String((value as { from_features: unknown }).from_features)
        } else if (field.kind === 'json' || field.kind === 'interval' || typeof value === 'object') {
            out[field.name] = JSON.stringify(value)
        } else {
            out[field.name] = String(value)
        }
    }
    return out
}

function columnValue(column: SettingField, raw: string | boolean | undefined): unknown {
    if (column.widget === 'checkbox') return raw === true
    const text = typeof raw === 'string' ? raw.trim() : ''
    return text ? scalar(column.kind, text) : undefined
}

/**
 * The destination settings the fields give: empty fields and rows are left out, a ticked or
 * unticked box is always sent. Throws naming the setting that cannot be read.
 */
export function toSettings(
    settings: Values['settings'],
    rows: Record<string, Row[]>,
    fields: SettingField[],
): Record<string, unknown> {
    const out: Record<string, unknown> = {}
    for (const field of fields) {
        if (field.kind === 'rows') {
            const kept: Record<string, unknown>[] = []
            ;(rows[field.name] ?? []).forEach((row, index) => {
                const values: Record<string, unknown> = {}
                let entered = row[STORED] === true
                for (const column of field.columns ?? []) {
                    try {
                        const value = columnValue(column, row[column.name])
                        if (value === undefined) continue
                        values[column.name] = value
                        if (column.widget !== 'checkbox' || value === true) entered = true
                    } catch (error) {
                        throw new Error(
                            `destination setting '${field.name}' row ${index + 1}: ${(error as Error).message}`,
                            { cause: error },
                        )
                    }
                }
                if (entered) kept.push(values)
            })
            if (kept.length) out[field.name] = kept
            continue
        }
        const raw = settings[field.name]
        if (field.widget === 'checkbox') {
            out[field.name] = raw === true
            continue
        }
        const text = typeof raw === 'string' ? raw.trim() : ''
        if (!text) continue
        try {
            out[field.name] = field.kind === 'json' ? json(text) : scalar(field.kind, text)
        } catch (error) {
            throw new Error(`destination setting '${field.name}': ${(error as Error).message}`, { cause: error })
        }
    }
    return out
}

/** Like `toSettings`, leaving out what cannot be read: the settings so far, for a lookup's search. */
export function settingsSoFar(
    settings: Values['settings'],
    rows: Record<string, Row[]>,
    fields: SettingField[],
): Record<string, unknown> {
    const out: Record<string, unknown> = {}
    for (const field of fields) {
        try {
            Object.assign(out, toSettings(settings, rows, [field]))
        } catch {
            // Still being typed.
        }
    }
    return out
}

/** A row's values so far, for a lookup's search in that row. */
export function rowSoFar(row: Row): Record<string, unknown> {
    return Object.fromEntries(Object.entries(row).filter(([key, value]) => key !== STORED && value !== ''))
}

/** Each stored setting as its field shows it; a list setting's rows, then one empty row to fill in. */
export function fromSettings(
    stored: Record<string, unknown>,
    fields: SettingField[],
): { settings: Record<string, string | boolean>; rows: Record<string, Row[]> } {
    const settings: Record<string, string | boolean> = {}
    const rows: Record<string, Row[]> = {}
    for (const field of fields) {
        const value = stored[field.name]
        if (field.kind === 'rows') {
            const list = Array.isArray(value) ? value.filter((row) => row && typeof row === 'object') : []
            rows[field.name] = [
                ...list.map((row: Record<string, unknown>) => {
                    const shown: Row = { [STORED]: true }
                    for (const column of field.columns ?? []) {
                        const cell = row[column.name]
                        if (column.widget === 'checkbox') shown[column.name] = cell === true
                        else if (cell !== undefined && cell !== null) shown[column.name] = String(cell)
                    }
                    return shown
                }),
                {},
            ]
        } else if (field.widget === 'checkbox') {
            settings[field.name] = value === true
        } else if (value !== undefined && value !== null) {
            settings[field.name] = field.kind === 'json' ? JSON.stringify(value) : String(value)
        }
    }
    return { settings, rows }
}
