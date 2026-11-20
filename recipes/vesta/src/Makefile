# Vesta: Athenadria's init, in Aegis.
# As poweroff, reboot or halt (links to it) it shuts the system down.

AEGIS ?= aegis

all: bin/vesta bin/vesta-net bin/vesta-time bin/vesta-dev bin/vesta-tmpfiles bin/vesta-power bin/vesta-early bin/libudev.so.1 bin/libsystemd.so.0

bin/libsystemd.so.0: libsystemd.aeg udev_core.aeg bus.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build --library bin/libsystemd.so.0 libsystemd.aeg

bin/libudev.so.1: libudev.aeg udev_core.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build --library bin/libudev.so.1 libudev.aeg

bin/vesta-early: early.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build early.aeg
	mv early bin/vesta-early

bin/vesta-power: power.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build power.aeg
	mv power bin/vesta-power

bin/vesta-tmpfiles: tmpfiles.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build tmpfiles.aeg
	mv tmpfiles bin/vesta-tmpfiles

bin/vesta-dev: devd.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build devd.aeg
	mv devd bin/vesta-dev

bin/vesta-net: netd.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build netd.aeg
	mv netd bin/vesta-net

bin/vesta-time: time.aeg net.aeg
	mkdir -p bin
	$(AEGIS) build time.aeg
	mv time bin/vesta-time

bin/vesta: vesta.aeg
	mkdir -p bin
	$(AEGIS) build vesta.aeg
	mv vesta bin/vesta
	cd bin && for n in poweroff reboot halt; do ln -sf vesta "$$n"; done

# A stand-in init for tests/initramfs_test.sh
bin/rootcheck: tests/rootcheck.aeg net.aeg
	mkdir -p bin
	cd tests && AEGIS_PATH=.. $(AEGIS) build rootcheck.aeg
	mv tests/rootcheck bin/rootcheck

clean:
	rm -rf bin vesta netd time devd tmpfiles power early

.PHONY: all clean
