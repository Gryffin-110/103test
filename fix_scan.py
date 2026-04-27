f=open(r'c:\Users\9527\Desktop\103_compressor_hmi\main.py','r',encoding='utf-8')
c=f.read()
f.close()

old='    def eventFilter(self, obj, event):\n        """事件过滤器 - 仅在点击输入控件时触发虚拟键盘"""\n        # 只处理鼠标左键点击事件\n        if event.type() != QEvent.MouseButtonPress:\n            return False\n        if event.button() != Qt.LeftButton:\n            return False\n        \n        # 如果键盘正在显示，禁用过滤器，防止干扰键盘按钮\n        global _keyboard_visible\n        if _keyboard_visible:\n            return False\n        \n        # 获取被点击的控件\n        clicked_widget = obj'

new='    def eventFilter(self, obj, event):\n        global _keyboard_visible\n        \n        # 键盘显示时检测扫码枪输入\n        if _keyboard_visible and event.type() == QEvent.KeyPress:\n            current_time = int(time.time() * 1000)\n            if event.key() in (Qt.Key_Return, Qt.Key_Enter):\n                if self._scan_buffer and (current_time - self._scan_last_time) < self._scan_timeout:\n                    logger.info(f"[扫码枪] 键盘中检测到扫码: {self._scan_buffer}")\n                    self._close_keyboard_and_input(self._scan_buffer)\n                    self._scan_buffer = ""\n                    return True\n            else:\n                char = event.text()\n                if char:\n                    if current_time - self._scan_last_time > self._scan_timeout:\n                        self._scan_buffer = ""\n                    if len(self._scan_buffer) < 50:\n                        self._scan_buffer += char\n                    self._scan_last_time = current_time\n                return False\n        \n        if event.type() != QEvent.MouseButtonPress:\n            return False\n        if event.button() != Qt.LeftButton:\n            return False\n        \n        if _keyboard_visible:\n            return False\n        \n        clicked_widget = obj'

if old in c:
    c=c.replace(old,new)
    f=open(r'c:\Users\9527\Desktop\103_compressor_hmi\main.py','w',encoding='utf-8')
    f.write(c)
    f.close()
    print('done')
else:
    print('pattern not found')
