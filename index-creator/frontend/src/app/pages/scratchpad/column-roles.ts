/**
 * User-facing role keys for the column-mapping UI. Each maps to an engine
 * `InputColumn` (semantic, identifier_type, data_type, transform).
 * We never show internal names like `raw_weight` in labels.
 */
export const COLUMN_ROLE_OPTIONS: {
  value: string;
  label: string;
  shortHint: string;
}[] = [
  { value: '__unused__', label: '— Not used —', shortHint: 'This column is ignored for the index' },
  { value: 'id_isin', label: 'ISIN (identifies each security)', shortHint: 'International Security Identification Number' },
  { value: 'id_sedol', label: 'SEDOL (identifies each security)', shortHint: 'Stock Exchange Daily Official List code' },
  { value: 'id_ticker', label: 'Ticker symbol', shortHint: 'Exchange ticker' },
  { value: 'id_cusip', label: 'CUSIP (identifies each security)', shortHint: 'North American security ID' },
  { value: 'id_name', label: 'Company / security name', shortHint: 'Name only — weaker for matching' },
  {
    value: 'sizing',
    label: 'Dollar size or “how big” each line is',
    shortHint: 'E.g. market value, notional, or any number we convert to % of the total index',
  },
  {
    value: 'weight_dec',
    label: 'Weight already in decimal form (e.g. 0.05 = 5%)',
    shortHint: 'Column is already a fraction, not a dollar amount',
  },
  { value: 'percent_whole_sizing', label: 'Weight as whole-number percent (5 = 5%)', shortHint: 'We divide by 100 to match the engine' },
  { value: 'qty', label: 'Share quantity (shares held)', shortHint: 'Number of shares' },
  { value: 'sector', label: 'Sector (optional extra)', shortHint: 'Industry sector label' },
  { value: 'country', label: 'Country (optional extra)', shortHint: 'Country code or name' },
  { value: 'currency', label: 'Currency (optional extra)', shortHint: 'Currency code' },
  { value: 'notes', label: 'Notes (optional text)', shortHint: 'Free text' },
  { value: 'exclusion', label: 'Exclusion / reason (restricted lists)', shortHint: 'Why a name is excluded' },
];

export type InputColumnJson = {
  source_name: string;
  semantic: string;
  identifier_type?: string | null;
  data_type: 'string' | 'number' | 'boolean';
  required: boolean;
  transform?: { op: 'divide_by' | 'multiply_by'; value: number; reason?: string | null } | null;
};

/** Build engine column spec from a role dropdown value. Returns null = omit column (not used). */
export function roleToInputColumn(
  sourceName: string,
  role: string,
): InputColumnJson | null {
  if (!role || role === '__unused__') return null;

  if (role === 'id_ticker') {
    return {
      source_name: sourceName,
      semantic: 'security_identifier',
      identifier_type: 'ticker',
      data_type: 'string',
      required: true,
    };
  }
  if (role === 'id_isin') {
    return {
      source_name: sourceName,
      semantic: 'security_identifier',
      identifier_type: 'isin',
      data_type: 'string',
      required: true,
    };
  }
  if (role === 'id_sedol') {
    return {
      source_name: sourceName,
      semantic: 'security_identifier',
      identifier_type: 'sedol',
      data_type: 'string',
      required: true,
    };
  }
  if (role === 'id_cusip') {
    return {
      source_name: sourceName,
      semantic: 'security_identifier',
      identifier_type: 'cusip',
      data_type: 'string',
      required: true,
    };
  }
  if (role === 'id_name') {
    return {
      source_name: sourceName,
      semantic: 'security_identifier',
      identifier_type: 'name',
      data_type: 'string',
      required: true,
    };
  }
  if (role === 'sizing') {
    return { source_name: sourceName, semantic: 'raw_weight', data_type: 'number', required: true };
  }
  if (role === 'weight_dec') {
    return { source_name: sourceName, semantic: 'weight', data_type: 'number', required: true };
  }
  if (role === 'percent_whole_sizing') {
    return {
      source_name: sourceName,
      semantic: 'raw_weight',
      data_type: 'number',
      required: true,
      transform: {
        op: 'divide_by',
        value: 100,
        reason: 'File uses whole numbers for percents; engine uses decimals',
      },
    };
  }
  if (role === 'qty') {
    return { source_name: sourceName, semantic: 'quantity', data_type: 'number', required: true };
  }
  if (role === 'sector') {
    return { source_name: sourceName, semantic: 'sector', data_type: 'string', required: false };
  }
  if (role === 'country') {
    return { source_name: sourceName, semantic: 'country', data_type: 'string', required: false };
  }
  if (role === 'currency') {
    return { source_name: sourceName, semantic: 'currency', data_type: 'string', required: false };
  }
  if (role === 'notes') {
    return { source_name: sourceName, semantic: 'notes', data_type: 'string', required: false };
  }
  if (role === 'exclusion') {
    return { source_name: sourceName, semantic: 'exclusion_reason', data_type: 'string', required: false };
  }
  return null;
}

export function defaultInputIdFromFilename(filename: string): string {
  const base = filename.replace(/\.[^.]+$/, '');
  const slug = base
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return (slug || 'input').slice(0, 64);
}
