import { test } from "node:test";
import assert from "node:assert/strict";
import { diskSummary, driveRows } from "../../src/chatserve/static/storage.js";

const devices = [
  {name: "sda", type: "disk", size_bytes: 400, model: "Disk A", tran: "sata"},
  {name: "sda1", type: "part", size_bytes: 150, mountpoint: "/"},
  {name: "sdaa", type: "disk", size_bytes: 800, rotational: "1"},
  {name: "vg-lv", type: "lvm", size_bytes: 100, mountpoint: "/data"},
  {name: "md0", type: "raid5", size_bytes: 300}
];

test("raw capacity counts whole disks without repeating names or adding logical volumes", () => {
  assert.deepEqual(diskSummary([...devices, devices[0]]), {count: 2, total: 1200});
  assert.deepEqual(diskSummary(), {count: 0, total: null});
  assert.equal(diskSummary([...devices, {name:"sdb",type:"disk"}]).total, null);
});

test("an exact device match supplies capacity, preserving unmapped and unmounted entries", () => {
  const entries = [{device:"/dev/sda", size:"", mountpoints:"/,,/boot/efi", logical_volume:"None"},
    {device:"/dev/dm-0", logical_volume:"vg-lv", power_on:"—"},
    {device:"/dev/unknown", size:"5T", mountpoints:"MOUNTPOINT"}];
  const rows = driveRows(devices, entries);
  assert.deepEqual(rows.map(r => r.capacity), [400,100,undefined,800]);
  assert.equal(rows[0].mounts, "/、/boot/efi");
  assert.equal(rows[0].volume, "");
  assert.equal(rows[1].type, "逻辑卷");
  assert.equal(rows[1].mounts, "/data");
  assert.equal(rows[2].size, "5T");
  assert.equal(rows[3].type, "机械");
  assert.equal(driveRows([...devices,devices[3]], entries)[1].capacity, undefined);
  assert.deepEqual(driveRows(), []);
});
