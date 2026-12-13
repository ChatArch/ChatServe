// df describes mounted filesystems. Only whole lsblk disks count towards raw capacity.
export function diskSummary(devices = []) {
  const disks = new Map();
  for (const item of devices) {
    if (item.type === "disk" && item.name) disks.set(item.name, item.size_bytes);
  }
  const sizes = [...disks.values()];
  return {
    count: sizes.length,
    total: sizes.length && sizes.every(Number.isFinite) ? sizes.reduce((a, b) => a + b, 0) : null
  };
}

export function field(value) {
  return !value || /^(?:none|null|—|mountpoint)$/i.test(value.trim()) ? "" : value.trim();
}

// getdevices may have no size for an unmounted disk. Match exact names, never prefixes or sizes.
export function driveRows(devices = [], summaries = []) {
  const blocks = new Map();
  const volumes = new Map();
  for (const block of devices) {
    if (!block.name) continue;
    blocks.set(block.name, block);
    if (block.type === "lvm") {
      volumes.set(block.name, volumes.has(block.name) ? null : block);
    }
  }
  const rows = [];
  const seen = new Set();
  function append(entry, block) {
    const mount = field(entry.mountpoints).split(",").map(field).filter(Boolean);
    const medium = field(entry.drive_type) ||
      (block?.rotational === "1" ? "机械" : block?.rotational === "0" ? "固态" : "");
    rows.push({
      device: field(entry.device) || (block && "/dev/" + block.name),
      model: block?.model,
      type: block?.type === "lvm" ? "逻辑卷" : medium,
      bus: block?.tran?.toUpperCase(),
      capacity: block?.size_bytes,
      size: field(entry.size),
      power: field(entry.power_on),
      volume: field(entry.logical_volume),
      mounts: mount.length ? mount.join("、") : block?.mountpoint
    });
  }
  for (const entry of summaries) {
    const name = field(entry.device).replace(/^\/dev\//, "");
    const block = blocks.get(name) || (/^dm-\d+$/.test(name) && volumes.get(field(entry.logical_volume)));
    if (block) seen.add(block.name);
    append(entry, block);
  }
  for (const block of blocks.values()) {
    if (block.type === "disk" && !seen.has(block.name)) append({}, block);
  }
  return rows;
}
