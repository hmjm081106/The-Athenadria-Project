# Aegis: the programming language of Athenadria.
# The compiler is written in Ada and builds with GNAT (gcc-ada).
# lib/prelude.aeg, Aegis's own runtime written in Aegis, is built into
# the compiler as src/aegis-prelude.ads.

GNATFLAGS = -O2 -gnat2022 -gnatwa -gnatwJ -gnatwe

aegis: src/*.ads src/*.adb src/aegis-prelude.ads
	mkdir -p obj
	gnatmake -q $(GNATFLAGS) -D obj -Isrc src/aegis_driver.adb -o aegis

src/aegis-prelude.ads: lib/prelude.aeg
	{ echo '--  Made from lib/prelude.aeg by make: edit that file instead.'; \
	  echo 'package Aegis.Prelude is'; \
	  echo '   LF : constant Character := ASCII.LF;'; \
	  echo '   Source : constant String :='; \
	  sed 's/"/""/g; s/^/      "/; s/$$/" \& LF \&/' lib/prelude.aeg; \
	  echo '      "";'; \
	  echo 'end Aegis.Prelude;'; } > $@

test: aegis
	tests/run.sh

clean:
	rm -rf obj aegis src/aegis-prelude.ads

.PHONY: test clean
