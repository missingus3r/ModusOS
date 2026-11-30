import sys; sys.path.insert(0,'.'); import vm
for _ in range(int(sys.argv[1]) if len(sys.argv)>1 else 60): vm.qmp(("input-send-event",{"events":[{"type":"btn","data":{"button":"wheel-down","down":True}},{"type":"btn","data":{"button":"wheel-down","down":False}}]}))
