/*
 * arith.h -- shell arithmetic, the inside of $(( )) (roadmap stage 4).
 *
 * C integer expressions over 64-bit signed values, as bash does them:
 *
 *   numbers     42  0x2a  052 (octal)
 *   variables   x  (unset or empty is 0; a value that is itself an
 *               expression is evaluated, so x=y y=3 gives 3)
 *   operators   ( )  ++ -- (pre and post, on variables)  + - ! ~ (unary)
 *               **  * / %  + -  << >>  < <= > >=  == !=  &  ^  |  &&  ||
 *               ?:  = += -= *= /= %= <<= >>= &= ^= |=  ,
 *
 * Overflow wraps around (two's complement) instead of being undefined.
 * && || and ?: short-circuit: an assignment in the branch not taken does
 * not happen, and neither does its division by zero.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_ARITH_H
#define ASH_ARITH_H

#include <stddef.h>

/* Evaluate expr. Returns 0 and the value in *out, or -1 with a short
 * message in err (no "ash: " prefix). An empty expression is 0. */
int arith_eval(const char *expr, long *out, char *err, size_t errlen);

#endif
