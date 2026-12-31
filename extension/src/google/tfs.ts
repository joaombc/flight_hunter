/**
 * Google Flights keeps the search in the `tfs` URL parameter: a base64url protobuf message.
 * There is no public schema. Field numbers were checked against live URLs on 2026-12-31.
 *
 *   3   leg (repeated)      2 date, 5 max stops, 13 from, 14 to (each: 2 = airport or place id)
 *   8   traveller (repeated) 1 adult, 2 child, 3 infant in seat, 4 infant on lap
 *   9   cabin               1 economy, 2 premium economy, 3 business, 4 first
 *   19  trip                1 round trip, 2 one way, 3 multi-city
 */
import type { FoundSearch } from "./types";

type Field = { no: number; value: number | Uint8Array };

function readVarint(bytes: Uint8Array, at: number): [number, number] {
  let value = 0;
  let scale = 1;
  while (at < bytes.length) {
    const byte = bytes[at++];
    value += (byte & 0x7f) * scale; // may lose precision on 64-bit values, which we do not use
    if (byte < 0x80) return [value, at];
    scale *= 128;
  }
  throw new Error("truncated");
}

function readFields(bytes: Uint8Array): Field[] {
  const fields: Field[] = [];
  let at = 0;
  while (at < bytes.length) {
    let tag: number;
    [tag, at] = readVarint(bytes, at);
    const no = Math.floor(tag / 8);
    const wire = tag % 8;
    if (wire === 0) {
      let value: number;
      [value, at] = readVarint(bytes, at);
      fields.push({ no, value });
    } else if (wire === 2) {
      let size: number;
      [size, at] = readVarint(bytes, at);
      if (at + size > bytes.length) throw new Error("truncated");
      fields.push({ no, value: bytes.subarray(at, at + size) });
      at += size;
    } else if (wire === 1) at += 8;
    else if (wire === 5) at += 4;
    else throw new Error("unknown wire type");
  }
  return fields;
}

const messages = (fields: Field[], no: number) =>
  fields.filter((f) => f.no === no && f.value instanceof Uint8Array).map((f) => f.value as Uint8Array);
const numbers = (fields: Field[], no: number) =>
  fields.filter((f) => f.no === no).flatMap((f) => (typeof f.value === "number" ? [f.value] : [...f.value]));
const text = (fields: Field[], no: number) => {
  const [first] = messages(fields, no);
  return first && new TextDecoder().decode(first);
};

export const CABINS = ["economy", "premium_economy", "business", "first"] as const;

export function decodeTfs(tfs: string): FoundSearch | null {
  try {
    const raw = atob(tfs.replace(/-/g, "+").replace(/_/g, "/"));
    const root = readFields(Uint8Array.from(raw, (c) => c.charCodeAt(0)));
    const legs = messages(root, 3).map(readFields);
    if (!legs.length || numbers(root, 19)[0] === 3) return null;

    const airport = (leg: Field[], no: number) => {
      const place = messages(leg, no)[0];
      const code = place && text(readFields(place), 2);
      return code && /^[A-Z]{3}$/.test(code) ? code : undefined; // cities are ids such as /m/01cx_
    };
    const day = (leg?: Field[]) => {
      const value = leg && text(leg, 2);
      return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : undefined;
    };
    const travellers = numbers(root, 8);
    const count = (kind: number) => travellers.filter((t) => t === kind).length;
    const stops = numbers(legs[0], 5)[0];

    return {
      origin: airport(legs[0], 13),
      destination: airport(legs[0], 14),
      departure_date: day(legs[0]),
      return_date: day(legs[1]) ?? null,
      cabin: CABINS[(numbers(root, 9)[0] ?? 1) - 1],
      ...(travellers.length && {
        adults: count(1),
        children: count(2),
        infants_in_seat: count(3),
        infants_on_lap: count(4),
      }),
      ...(stops !== undefined && stops <= 2 && { max_stops: stops }),
    };
  } catch {
    return null;
  }
}
