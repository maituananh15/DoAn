#pragma once
#include <string.h>
inline bool isPortalHome(const char *host, const char *path) {
  return (!strcmp(host,"10.0.0.1") || !strcmp(host,"10.0.0.1:80")) && !strcmp(path,"/");
}
