#include <cassert>
#include <cstdint>
#include "../Hardware_Check/button_input.h"
int main() {
  using E = ButtonInput::Event;
  ButtonInput b;
  assert(b.update(true,100)==E::None);
  assert(b.update(false,110)==E::None); // Contact bounce must not count.
  assert(b.update(true,120)==E::None);
  assert(b.update(true,150)==E::None);
  assert(b.update(false,200)==E::None);
  assert(b.update(false,230)==E::ShortPress);
  assert(b.update(false,260)==E::None);
  assert(b.update(true,1000)==E::None);
  assert(b.update(true,1030)==E::None);
  assert(b.update(true,3029)==E::None);
  assert(b.update(true,3030)==E::LongPress);
  assert(b.update(true,6000)==E::None); // One event for a held button.
  assert(b.update(false,6100)==E::None);
  assert(b.update(false,6130)==E::None); // No short press after long press.
  ButtonInput wrap;
  assert(wrap.update(true,UINT32_MAX-100)==E::None);
  assert(wrap.update(true,UINT32_MAX-70)==E::None);
  assert(wrap.update(true,1930)==E::LongPress); // millis() rollover.
}
