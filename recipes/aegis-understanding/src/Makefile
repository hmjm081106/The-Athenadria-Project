CC = gcc
PKGS = gtk4 gtksourceview-5 vte-2.91-gtk4
PREFIX ?= /usr/local
DATADIR = $(PREFIX)/share/aegis-understanding
CFLAGS ?= -O2
CFLAGS += -Wall -Wextra -Iinclude $(shell pkg-config --cflags $(PKGS)) -DAU_DATADIR='"$(DATADIR)"'
LDLIBS = $(shell pkg-config --libs $(PKGS))

TARGET = aegis-understand
SOURCES = src/main.c src/editor.c src/checker.c src/runner.c
HEADERS = include/editor.h include/ide.h include/checker.h include/runner.h

.PHONY: all clean install

all: $(TARGET)

$(TARGET): $(SOURCES) $(HEADERS)
	$(CC) $(CFLAGS) $(SOURCES) -o $(TARGET) $(LDLIBS)

install: $(TARGET)
	install -Dm755 $(TARGET) $(DESTDIR)$(PREFIX)/bin/$(TARGET)
	install -Dm644 data/aegis.lang $(DESTDIR)$(DATADIR)/aegis.lang
	install -Dm644 data/athenadria-day.xml $(DESTDIR)$(DATADIR)/athenadria-day.xml
	install -Dm644 data/athenadria-night.xml $(DESTDIR)$(DATADIR)/athenadria-night.xml
	install -Dm644 data/org.athenadria.aegisunderstand.desktop \
		$(DESTDIR)$(PREFIX)/share/applications/org.athenadria.aegisunderstand.desktop
	install -Dm644 data/aegis-understanding.svg \
		$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/org.athenadria.aegisunderstand.svg

clean:
	rm -f $(TARGET)
