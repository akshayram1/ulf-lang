// Made by ulf from arcade.ulf. Do not edit.
// Whole numbers of 64 bits come back as bigint, because number cannot hold them all.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).

export function points(gems: number | bigint): bigint;
export function DoubleScore(score: number | bigint): bigint;
export function collect(gems: number | bigint, bonus: boolean): bigint;
export function play(gems: number | bigint, bonus: boolean): bigint;
