#include <cassert>
#include "../QR_Check/captive_route.h"
int main() {
 assert(isPortalHome("10.0.0.1","/"));
 assert(isPortalHome("10.0.0.1:80","/"));
 assert(!isPortalHome("captive.apple.com","/hotspot-detect.html"));
 assert(!isPortalHome("www.apple.com","/library/test/success.html"));
 assert(!isPortalHome("captive.apple.com","/"));
 assert(!isPortalHome("10.0.0.1","/generate_204"));
 assert(!isPortalHome("10.0.0.1.evil.test","/"));
}
