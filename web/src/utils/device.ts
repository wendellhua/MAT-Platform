/** Shared device display formatters prioritizing market model name & hardware specs. */

export function deviceConnLabel(conn?: string): string {
  if (conn === "EMULATOR") return "模拟器";
  if (conn === "WIRELESS") return "无线";
  return "USB";
}

export function formatDeviceTitle(d: any): string {
  if (!d) return "";
  return d.market_name || d.hardware_json?.market_name || d.model || d.serial || "";
}

export function formatDeviceConfigSummary(d: any): string {
  if (!d) return "";
  const hw = d.hardware_json || {};
  const parts: string[] = [];
  const soc = d.soc_name || hw.soc_name;
  if (soc) parts.push(soc);
  const ram = d.ram_gb ?? hw.ram_gb;
  if (ram) parts.push(`${ram}GB`);
  if (d.os_version) parts.push(d.os_version);
  if (d.resolution) parts.push(d.resolution);
  if (!parts.length && d.abi) parts.push(d.abi);
  return parts.join(" · ");
}

export function formatDeviceOptionLabel(d: any, includeStatus = true): string {
  if (!d) return "";
  const title = formatDeviceTitle(d);
  const spec = formatDeviceConfigSummary(d);
  const status = includeStatus && d.status ? ` [${d.status}]` : "";
  return spec ? `${title} · ${spec}${status}` : `${title} (${d.serial || ""})${status}`;
}
