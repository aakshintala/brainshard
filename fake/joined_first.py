"""Throwaway: one conversation with a clip, a second agent and a restart. joined_first.py LIB LIBFAKE [openai|gemini]"""
import random, sys
from joined import *
lib, fake = bs.load(sys.argv[1]), load_fake(sys.argv[2])
s = Sim(lib, fake, sys.argv[3] if len(sys.argv) > 3 else "openai")
s.begin()
c = s.clock
c.run(c.now + 1000)
print("ready", s.host.ready)
s.person("make me a clip of a lighthouse", 900, [("on it", 900)], [("make_clip", '{"text":"a lighthouse"}'), ("weather", '{"n":"1"}')])
c.run(c.now + 4000)
s.person("and have someone write to my aunt", 900, [("handing that over", 1500)], [("hand_over", '{"text":"write to aunt"}')])
c.run(c.now + 3500)
s.person("tell me a story", 900, [("once there was a lamp that nobody lit and so the ships went by in the dark", 9000)])
c.run(c.now + 5000)
s.kill(random.Random(1))
s.begin()
c.run(c.now + 60000)
print("".join(x.decode() for x in s.store.disk))
print("errors", s.out.live.errors, "wrong", s.net.wrong, s.host.wrong)
print("faults", faults(s.store.disk, s.out, s.heard))
s.host.feed(bs.CLOSE); c.run()
print("over", s.host.over, s.host.ended, "held", s.host.hub.held(), faults(s.store.disk, s.out, s.heard))
