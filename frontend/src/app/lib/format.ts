export function formatNumber(value: number | undefined | null): string {
  return new Intl.NumberFormat("zh-CN").format(value ?? 0);
}

export function formatPercent(value: number | undefined | null, digits = 1): string {
  if (value === undefined || value === null || Number.isNaN(value)) {
    return "-";
  }
  const rendered = (value * 100).toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
  return `${rendered}%`;
}

export function formatConfidence(value: number | undefined | null, digits = 4): string {
  if (value === undefined || value === null || Number.isNaN(value)) {
    return "-";
  }
  return value.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
}

export function formatDateTime(value: string | undefined | null): string {
  if (!value) {
    return "-";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function formatList(values: Array<string | undefined | null>, maxItems = 4): string {
  const filtered = values.filter((value): value is string => Boolean(value && value.trim()));
  if (!filtered.length) {
    return "-";
  }
  if (filtered.length <= maxItems) {
    return filtered.join("、");
  }
  return `${filtered.slice(0, maxItems).join("、")} 等 ${filtered.length} 项`;
}

export function cn(...tokens: Array<string | false | null | undefined>): string {
  return tokens.filter(Boolean).join(" ");
}
