// Preloaded into WaveForms: when it applies its own "Black" theme, use the
// lab's colours (lab-theme.qss) instead. WaveForms saves an edited style sheet
// but goes back to the built-in one on every start.
//
// gcc -shared -fPIC -O2 -Wall -o lab-theme.so lab-theme.c
//
// Any other theme goes through untouched, and so does "Black" if the file
// cannot be read or a new WaveForms version changes that theme's text.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

// Qt 6's QString: no owner (d) means "text that outlives everyone".
typedef struct { void *d; const unsigned short *text; long long size; } String;
typedef void Apply(void *app, const String *sheet);

static const char BLACK[] = "*{background:#535353;color:white;";
static unsigned short text[8192];
static String theme = {0, text, 0};

__attribute__((constructor)) static void load(void) {
  unsetenv("LD_PRELOAD");  // not for the programs WaveForms starts
  const char *path = getenv("LAB_THEME");
  FILE *file = path ? fopen(path, "r") : 0;
  if (!file) return;
  long long n = 0;
  int c;
  while ((c = getc(file)) != EOF && c < 128 && n < 8191) text[n++] = c;
  if (c == EOF) theme.size = n;  // only if all of it was read, and is ASCII
  fclose(file);
}

static int is_black(const String *sheet) {
  long long n = sizeof BLACK - 1;
  if (sheet->size < n) return 0;
  for (long long i = 0; i < n; i++)
    if (sheet->text[i] != (unsigned char)BLACK[i]) return 0;
  return 1;
}

// QApplication::setStyleSheet(const QString &)
void _ZN12QApplication13setStyleSheetERK7QString(void *app, const String *sheet) {
  static Apply *apply;
  if (!apply) apply = (Apply *)dlsym(RTLD_NEXT, "_ZN12QApplication13setStyleSheetERK7QString");
  apply(app, theme.size && is_black(sheet) ? &theme : sheet);
}
