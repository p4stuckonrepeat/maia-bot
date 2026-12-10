"""Watch disconnects only after the final request-body message was delivered."""
import asyncio,threading
from contextlib import suppress
class DisconnectCancellation:
 def __init__(self,app):self.app=app
 async def __call__(self,scope,receive,send):
  if scope['type']!='http' or scope.get('path') not in ('/analyze','/study'):
   return await self.app(scope,receive,send)
  ready=asyncio.Event();cancelled=threading.Event();scope['tal_cancel']=cancelled
  if scope.get('method') in ('GET','HEAD'):ready.set()
  async def body_receive():
   message=await receive()
   if message['type']=='http.request' and not message.get('more_body',False):ready.set()
   if message['type']=='http.disconnect':cancelled.set()
   return message
  async def monitor():
   await ready.wait()
   while True:
    if (await receive())['type']=='http.disconnect':cancelled.set();return
  task=asyncio.create_task(monitor())
  try:await self.app(scope,body_receive,send)
  finally:
   task.cancel()
   with suppress(asyncio.CancelledError):await task
