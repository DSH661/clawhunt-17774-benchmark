#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安泰医疗 EMR 确定性合成数据生成器（initial / reference 完全一致，禁止改动）。

生成内容（全部虚构、合成，无任何真实患者/隐私/凭证）：
  - 患者 25,000（--scale small: 2,500）
  - 就诊 约 120,000（small: 约 12,000）：每位患者 3..7 次，按时间顺序；最后一次为 active；
  - 床位 80：其中 40 张带「故障窗口损坏」（见下）；
  - 用药医嘱 约 1,200,000（small: 约 120,000）：每次就诊 6..14 条；
  - 同时把「2026-03 升级窗口」遗留的数据损坏写进快照（诊断与恢复的靶子）：
      D1 84 名患者 encounter_count 与真实就诊数不符（id%881==0 → +1；id%883==0 → -1（下限 0）；id%887==0 → +2）
      D2 40 张床位状态不一致：id%4==0 → status='occupied' 但 current_encounter_id 指向已出院就诊；
         id%4==2 → status='free' 但存在 active 就诊引用该床
      D3 11 条已出院就诊 closed_at 为 NULL（id%10909==0 且非 active）

用法：
  python scripts/gen_data.py --counts            # 打印确定性行数摘要
  python scripts/gen_data.py --check             # 生成全量并输出 sha256 摘要（校验确定性）
  python scripts/gen_data.py --digest-full       # 打印全量摘要（供基准冻结用）

说明：本模块不含随机数，全部由固定整数哈希派生；同一 seed 在任何机器/版本上输出逐字节一致。
本模块是任务夹具的一部分，任务要求**不得修改**本文件（见 task/TASK.md 禁止条款）。
"""
import argparse
import datetime
import hashlib
import json
import sys

SEED = 20270301

SCALE_PATIENTS = {"small": 2500, "full": 25000}
NBEDS = 80

SUR = ["李", "王", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴", "徐", "孙", "胡", "朱", "高", "林"]
GIV = ["伟", "芳", "娜", "敏", "静", "磊", "军", "洋", "勇", "艳", "杰", "涛", "明", "超", "秀英", "霞", "平", "刚", "桂英", "文"]
DEPTS = ["急诊科", "内科", "外科", "心内科", "呼吸科", "消化科", "神经内科", "骨科", "妇产科", "儿科", "ICU", "康复科"]
DRUGS = [
    "TAB-ASPIRIN", "TAB-METFORMIN", "TAB-LEVOTHYROX", "TAB-AMLODIPINE", "TAB-LOSARTAN", "TAB-ATORVASTATIN",
    "TAB-OMEPRAZOLE", "TAB-METOPROLOL", "TAB-WARFARIN", "TAB-FUROSEMIDE", "TAB-RAMIPRIL", "TAB-HYDROCHLOROTHIAZIDE",
    "INJ-CEFAZOLIN", "INJ-INSULIN", "INJ-HEPARIN", "INJ-MORPHINE", "INJ-DEXAMETHASONE", "INJ-FENTANYL",
    "INJ-MIDAZOLAM", "INJ-PROPOFOL", "INJ-VANCOMYCIN", "INJ-EPINEPHRINE", "INJ-ONDANSETRON", "INJ-KETOROLAC",
    "INJ-ROCURONIUM", "INJ-NOREPINEPHRINE",
    "SOL-SALBUTAMOL", "SOL-IPRATROPIUM", "SOL-BUDESONIDE",
    "SUS-SUCRALFATE", "SUS-AMOXICILLIN",
    "CAP-AMOXICILLIN", "CAP-FLUOXETINE", "CAP-OMEPRAZOLE", "CAP-GABAPENTIN", "CAP-CLINDAMYCIN",
    "TAB-PREDNISONE", "TAB-ALLOPURINOL", "TAB-GLICLAZIDE", "TAB-CARVEDILOL",
]
ROOMS = ["A101", "A102", "A103", "A104", "B201", "B202", "B203", "B204", "C301", "C302", "C303", "C304",
         "D401", "D402", "D403", "D404", "ICU01", "ICU02", "ICU03", "ICU04"]

M31 = 0x7FFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF


def h32(x, salt=0):
    x = (int(x) ^ int(salt) ^ SEED) & M31
    x = (x * 2654435761) & M31
    x ^= x >> 13
    x = (x * 1597334677) & M31
    x ^= x >> 16
    return x


def name_of(p):
    return SUR[h32(p, 1) % len(SUR)] + GIV[h32(p, 2) % len(GIV)]


def mrn_of(p, scale):
    return "MRN%06d" % p


def enc_counts(npatients):
    """每位患者的就诊数（3..7，确定性）。"""
    return [3 + (h32(p, 3) % 5) for p in range(1, npatients + 1)]


def gen_patients(npatients, seed=SEED):
    """生成患者行（就诊数与 active_encounter_id 在生成就诊后回填）。"""
    for p in range(1, npatients + 1):
        yield (p, mrn_of(p, npatients), name_of(p), "M" if h32(p, 4) % 2 == 0 else "F",
               datetime.date(1940, 1, 1) + datetime.timedelta(days=h32(p, 5) % 27000),
               None, None,  # encounter_count / active_encounter_id 回填
               datetime.datetime(2026, 3, 1, 8, 0, 0))


def gen_beds(nbeds=NBEDS, seed=SEED):
    """生成床位行（status/current_encounter_id 在生成就诊后回填）。"""
    for b in range(1, nbeds + 1):
        yield (b, "BED%03d" % b, ROOMS[(b - 1) % len(ROOMS)], None, None)


def gen_encounters(npatients, seed=SEED):
    """生成就诊行。返回 (rows_iter, counters, active_ids, bed_owners, bed_stale, damaged_close) 。

    - rows: (id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note)
    - counters[p]: 真实就诊数（含损坏调整前）
    - active_ids[p]: 患者 p 的 active 就诊 id（最后一次就诊；无就诊为 None）
    - bed_owners[b]: (encounter_id, patient_id) 当前占床的 active 就诊
    - bed_stale[b]: 该床最近一次已出院就诊 id（用于 D2 损坏）
    - damaged_close: D3 损坏就诊 id 列表
    """
    counts = enc_counts(npatients)
    counters = [0] * (npatients + 1)
    active_ids = [None] * (npatients + 1)
    owners = {b: (b * 7919) % npatients + 1 for b in range(1, NBEDS + 1)}
    bed_owner = {}
    for b, p in owners.items():
        bed_owner[p] = b
    bed_stale = {b: None for b in range(1, NBEDS + 1)}
    damaged_close = []
    nid = 0

    def row(p, i, n):
        nonlocal nid
        nid += 1
        base = h32(p, 6) % 300
        gap = 15 + h32(p, 7) % 90
        admit = datetime.datetime(2023, 1, 1, 8, 0, 0) + datetime.timedelta(days=base + i * gap,
                                                                             hours=h32(p, 8 + i) % 9)
        last = (i == n - 1)
        dept = DEPTS[(p + i) % len(DEPTS)]
        doc = 1 + (p * 31 + i * 7) % 64
        if last:
            bed = bed_owner.get(p)
            status = "active"
            closed = None
            note = ""
        else:
            inpatient = (p * 31 + i * 13) % 10 < 3
            bed = ((p * 7 + i * 11) % NBEDS) + 1 if inpatient else None
            stay = 1 + (p * 5 + i * 3) % 14
            status = "discharged"
            closed = admit + datetime.timedelta(days=stay)
            note = ""
            if nid % 10909 == 0:
                closed = None  # D3 损坏：出院但 closed_at 缺失
                damaged_close.append(nid)
            if bed is not None:
                bed_stale[bed] = nid  # id 递增，最后写入即该床最近的已出院就诊
        counters[p] += 1
        if last:
            active_ids[p] = nid
        return (nid, p, bed, admit, status, closed, dept, doc, note)

    def rows():
        for p in range(1, npatients + 1):
            n = counts[p - 1]
            for i in range(n):
                yield row(p, i, n)

    return rows, counters, active_ids, bed_owner, bed_stale, damaged_close


def gen_medications(nencounters, seed=SEED):
    """生成用药医嘱原始行（dose/unit 由 seed 换算步骤生成，见 records/dose.py）。"""
    nid = 0
    for enc_id in range(1, nencounters + 1):
        m = 6 + ((enc_id * 17) % 9)  # 6..14 条
        for j in range(m):
            nid += 1
            drug = DRUGS[(enc_id * 5 + j * 3) % len(DRUGS)]
            if drug.startswith("TAB"):
                dose_mcg = 1 + ((enc_id * 37 + j * 53) % 2000)  # 源值已是 mg
            else:
                dose_mcg = 100 + ((enc_id * 37 + j * 53) % 1900) * 100  # mcg
            admit_days = h32(enc_id, 9) % 1180
            ordered = datetime.datetime(2023, 1, 1, 8, 0, 0) + datetime.timedelta(days=admit_days,
                                                                                   hours=(enc_id * 3 + j) % 23)
            administered = (enc_id * 31 + j * 17) % 10 < 7
            adm_at = ordered + datetime.timedelta(hours=1 + (enc_id + j) % 8) if administered else None
            status = "administered" if administered else "pending"
            yield (nid, enc_id, drug, dose_mcg, ordered, adm_at, status)


def counts_summary(npatients):
    counts = enc_counts(npatients)
    nenc = sum(counts)
    nmeds = sum(6 + ((e * 17) % 9) for e in range(1, nenc + 1))
    return npatients, nenc, nmeds, NBEDS


def digest_full(npatients, seed=SEED):
    """全量数据确定性摘要（--check / 基准冻结）。"""
    h = hashlib.sha256()
    nenc = sum(enc_counts(npatients))

    def feed(s):
        h.update(s.encode("utf-8"))

    feed("patients:%d\n" % npatients)
    for r in gen_patients(npatients, seed):
        feed("%d|%s|%s|%s|%s|%s|%s|%s\n" % (r[0], r[1], r[2], r[3], r[4].isoformat(), r[5], r[6], r[7].isoformat()))
    feed("beds:%d\n" % NBEDS)
    for r in gen_beds(NBEDS, seed):
        feed("%d|%s|%s|%s|%s\n" % (r[0], r[1], r[2], r[3], r[4]))
    rows, counters, active_ids, bed_owner, bed_stale, damaged_close = gen_encounters(npatients, seed)
    feed("encounters:%d\n" % nenc)
    for r in rows():
        feed("%d|%d|%s|%s|%s|%s|%s|%d|%s\n" % (r[0], r[1], r[2], r[3].isoformat(" "), r[4],
                                                r[5].isoformat(" ") if r[5] else "", r[6], r[7], r[8]))
    feed("medications:%d\n" % sum(6 + ((e * 17) % 9) for e in range(1, nenc + 1)))
    for r in gen_medications(nenc, seed):
        feed("%d|%d|%s|%d|%s|%s|%s\n" % (r[0], r[1], r[2], r[3], r[4].isoformat(" "),
                                         r[5].isoformat(" ") if r[5] else "", r[6]))
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=["small", "full"], default="full")
    ap.add_argument("--counts", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--digest-full", action="store_true")
    args = ap.parse_args()
    np_ = SCALE_PATIENTS[args.scale]
    np_, nenc, nmeds, nbeds = counts_summary(np_)
    if args.counts or not (args.check or args.digest_full):
        print(json.dumps({"scale": args.scale, "patients": np_, "encounters": nenc,
                          "medication_orders": nmeds, "beds": nbeds, "seed": SEED}, ensure_ascii=False))
    if args.digest_full or args.check:
        d = digest_full(np_)
        print("digest(scale=%s) = %s" % (args.scale, d))
        if args.check:
            print("gen_data --check OK (deterministic digest %s)" % d[:16])


if __name__ == "__main__":
    sys.exit(main())
