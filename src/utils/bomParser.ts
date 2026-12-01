export interface CustomBOMComponentInput {
  component_name: string;
  hs_code: string;
  annual_spend_crore: number;
}

export type BOMParseResult =
  | {
      ok: true;
      components: CustomBOMComponentInput[];
      totalSpendCrore: number;
    }
  | {
      ok: false;
      error: string;
    };

function splitCsvLine(line: string): string[] {
  const result: string[] = [];
  let current = '';
  let inQuotes = false;

  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        current += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === ',' && !inQuotes) {
      result.push(current.trim());
      current = '';
    } else {
      current += ch;
    }
  }
  result.push(current.trim());
  return result;
}

export function parseBomFileContent(fileName: string, content: string): BOMParseResult {
  const lower = fileName.toLowerCase();
  if (!lower.endsWith('.csv') && !lower.endsWith('.json')) {
    return {
      ok: false,
      error: 'Unsupported file format. Please upload a .csv or .json Bill of Materials file.',
    };
  }

  const trimmed = content.trim();
  if (!trimmed) {
    return {
      ok: false,
      error: 'Uploaded BOM file is empty.',
    };
  }

  if (lower.endsWith('.json')) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch (err: any) {
      return {
        ok: false,
        error: `Invalid JSON syntax: ${err?.message || 'Unable to parse JSON.'}`,
      };
    }

    let rawItems: unknown = parsed;
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const obj = parsed as Record<string, unknown>;
      if (Array.isArray(obj.components)) {
        rawItems = obj.components;
      } else if (Array.isArray(obj.bom)) {
        rawItems = obj.bom;
      } else {
        return {
          ok: false,
          error: 'JSON BOM must be an array of components or an object with a "components" or "bom" array.',
        };
      }
    }

    if (!Array.isArray(rawItems) || rawItems.length === 0) {
      return {
        ok: false,
        error: 'BOM JSON contains no component rows.',
      };
    }

    const components: CustomBOMComponentInput[] = [];
    for (let i = 0; i < rawItems.length; i++) {
      const item = rawItems[i];
      if (!item || typeof item !== 'object') {
        return { ok: false, error: `Row ${i + 1}: expected a JSON object.` };
      }
      const rec = item as Record<string, unknown>;
      const nameRaw = rec.component_name ?? rec.name;
      const spendRaw = rec.annual_spend_crore ?? rec.spend_crore ?? rec.spend;
      const hsRaw = rec.hs_code ?? rec.hs ?? '8542';

      const componentName = typeof nameRaw === 'string' ? nameRaw.trim() : '';
      if (!componentName) {
        return { ok: false, error: `Row ${i + 1}: missing required "component_name" (or "name").` };
      }

      if (spendRaw === undefined || spendRaw === null || spendRaw === '') {
        return { ok: false, error: `Row ${i + 1} (${componentName}): missing required "annual_spend_crore".` };
      }

      const spend = Number(spendRaw);
      if (!Number.isFinite(spend) || spend <= 0) {
        return {
          ok: false,
          error: `Row ${i + 1} (${componentName}): "annual_spend_crore" must be a positive number (> 0).`,
        };
      }

      components.push({
        component_name: componentName,
        hs_code: String(hsRaw || '8542').trim() || '8542',
        annual_spend_crore: spend,
      });
    }

    const totalSpendCrore = components.reduce((acc, c) => acc + c.annual_spend_crore, 0);
    return { ok: true, components, totalSpendCrore };
  }

  // CSV parsing
  const lines = trimmed
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l.length > 0);

  if (lines.length < 2) {
    return {
      ok: false,
      error: 'CSV BOM must include a header row and at least one component row.',
    };
  }

  const headers = splitCsvLine(lines[0]).map((h) => h.toLowerCase());
  const nameIdx = headers.findIndex((h) => h === 'component_name' || h === 'name');
  const spendIdx = headers.findIndex(
    (h) => h === 'annual_spend_crore' || h === 'spend_crore' || h === 'spend'
  );
  const hsIdx = headers.findIndex((h) => h === 'hs_code' || h === 'hs');

  if (nameIdx === -1 || spendIdx === -1) {
    return {
      ok: false,
      error:
        'Missing required CSV columns. Expected "component_name" (or "name") and "annual_spend_crore" (or "spend_crore").',
    };
  }

  const components: CustomBOMComponentInput[] = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = splitCsvLine(lines[i]);
    const componentName = (cols[nameIdx] ?? '').trim();
    const spendStr = (cols[spendIdx] ?? '').trim();
    const hsCode = hsIdx !== -1 ? (cols[hsIdx] ?? '').trim() || '8542' : '8542';

    if (!componentName) {
      return { ok: false, error: `CSV line ${i + 1}: missing component_name.` };
    }

    if (!spendStr) {
      return { ok: false, error: `CSV line ${i + 1} (${componentName}): missing annual_spend_crore.` };
    }

    const spend = Number(spendStr);
    if (!Number.isFinite(spend) || spend <= 0) {
      return {
        ok: false,
        error: `CSV line ${i + 1} (${componentName}): annual_spend_crore must be a positive number (> 0).`,
      };
    }

    components.push({
      component_name: componentName,
      hs_code: hsCode,
      annual_spend_crore: spend,
    });
  }

  if (components.length === 0) {
    return { ok: false, error: 'CSV BOM contains no valid component rows.' };
  }

  const totalSpendCrore = components.reduce((acc, c) => acc + c.annual_spend_crore, 0);
  return { ok: true, components, totalSpendCrore };
}
