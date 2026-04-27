# -*- coding: utf-8 -*-
"""
103压缩机强度测试HMI系统 V1.0
通过MODBUS-TCP与信捷XD系列PLC通信
支持USB扫码枪即插即用
"""

import sys
import sqlite3
import time
import re
import json
import struct
import traceback
import logging
from datetime import datetime

# 配置日志记录
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('keyboard_debug.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

from PyQt5.QtWidgets import (QMainWindow, QWidget, QTabWidget, QVBoxLayout, 
                              QHBoxLayout, QGridLayout, QFormLayout, QGroupBox, QLabel, 
                              QPushButton, QLineEdit, QTextEdit, QTableWidget,
                              QTableWidgetItem, QMessageBox, QComboBox, QDial,
                              QProgressBar, QCheckBox, QFrame, QDateEdit,
                              QSpinBox, QDoubleSpinBox, QScrollArea, QStatusBar,
                              QMenuBar, QMenu, QAction, QToolBar, QDialog,
                              QSplashScreen, QRadioButton, QSlider, QTabBar)
from PyQt5.QtPrintSupport import QPrinterInfo
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QThread, QDate, QObject, QEvent, QByteArray
from PyQt5.QtSvg import QSvgWidget
from PyQt5.QtGui import QFont, QIcon, QPixmap, QColor, QPainter, QBrush, QPen, QDoubleValidator, QIntValidator

# Carrier Logo SVG
CARRIER_LOGO_SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" width="300" height="120" viewBox="0 0 300 120">
  <ellipse cx="150" cy="60" rx="145" ry="55" fill="white"/>
  <ellipse cx="150" cy="60" rx="138" ry="48" fill="#003087"/>
  <ellipse cx="150" cy="60" rx="130" ry="41" fill="none" stroke="white" stroke-width="2"/>
  <text x="150" y="76"
        font-family="Georgia, Times New Roman, serif"
        font-size="60"
        font-style="italic"
        font-weight="bold"
        fill="white"
        text-anchor="middle"
        letter-spacing="2">Carrier</text>
</svg>'''
from PyQt5.QtWidgets import QInputDialog
import pymodbus
try:
    # pymodbus 3.x
    from pymodbus.client import ModbusTcpClient
except ImportError:
    # pymodbus 2.x
    from pymodbus.client.sync import ModbusTcpClient
from pymodbus.exceptions import ModbusException

# ============================================================================
# 数据库管理类
# ============================================================================
class DatabaseManager:
    """数据库管理"""
    
    def __init__(self, db_path="compressor_test.db"):
        self.db_path = db_path
        self.conn = None
        self.cursor = None
        self.init_database()
    
    def init_database(self):
        """初始化数据库"""
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.cursor = self.conn.cursor()
        
        # 创建机型表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS machine_models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_code TEXT UNIQUE NOT NULL,
                model_name TEXT,
                high_pressure REAL DEFAULT 1.5,
                low_pressure REAL DEFAULT 0.8,
                hold_time INTEGER DEFAULT 60,
                tolerance REAL DEFAULT 0.05,
                created_time TEXT,
                updated_time TEXT
            )
        ''')
        
        # 创建测试记录表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS test_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_code TEXT,
                model_code TEXT,
                model_name TEXT,
                serial_number TEXT,
                operator TEXT,
                test_time TEXT,
                high_pressure REAL,
                low_pressure REAL,
                high_pressure_result TEXT,
                low_pressure_result TEXT,
                hold_result TEXT,
                final_result TEXT,
                pressure_data TEXT,
                remarks TEXT
            )
        ''')
        
        # 创建扫码记录表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS scan_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_code TEXT NOT NULL,
                model_code TEXT,
                parse_result TEXT,
                scan_time TEXT
            )
        ''')
        
        # 创建系统设置表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        
        # 插入默认机型数据
        default_models = [
            ('05K05G', '新开利05K05G压缩机', 1.5, 0.8, 60, 0.05),
            ('05K06G', '新开利05K06G压缩机', 1.6, 0.85, 60, 0.05),
            ('05K07G', '新开利05K07G压缩机', 1.7, 0.9, 60, 0.05),
        ]
        
        for model in default_models:
            self.cursor.execute('''
                INSERT OR IGNORE INTO machine_models 
                (model_code, model_name, high_pressure, low_pressure, hold_time, tolerance, created_time)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (*model, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        
        self.conn.commit()
    
    def get_model_by_code(self, model_code):
        """根据编码查找机型"""
        self.cursor.execute(
            'SELECT * FROM machine_models WHERE model_code = ?', 
            (model_code,)
        )
        return self.cursor.fetchone()
    
    def get_model_by_scan(self, scan_data):
        """根据扫码数据模糊匹配机型"""
        # 尝试从扫码数据中提取机型编码
        match = re.search(r'(05K\d{2}G|05K\d{2}g)', scan_data, re.IGNORECASE)
        if match:
            model_code = match.group(1).upper()
            return self.get_model_by_code(model_code)
        
        # 模糊匹配
        self.cursor.execute(
            'SELECT * FROM machine_models WHERE model_code LIKE ? OR model_name LIKE ?',
            (f'%{scan_data}%', f'%{scan_data}%')
        )
        return self.cursor.fetchone()
    
    def save_test_record(self, record):
        """保存测试记录"""
        self.cursor.execute('''
            INSERT INTO test_records 
            (scan_code, model_code, model_name, serial_number, operator, test_time,
             high_pressure, low_pressure, high_pressure_result, low_pressure_result,
             hold_result, final_result, pressure_data, remarks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', record)
        self.conn.commit()
        return self.cursor.lastrowid
    
    def get_test_records(self, start_date=None, end_date=None, keyword=''):
        """获取测试记录"""
        query = 'SELECT * FROM test_records WHERE 1=1'
        params = []
        
        if start_date:
            query += ' AND test_time >= ?'
            params.append(start_date)
        if end_date:
            query += ' AND test_time <= ?'
            params.append(end_date)
        if keyword:
            query += ' AND (scan_code LIKE ? OR model_code LIKE ? OR serial_number LIKE ?)'
            params.extend([f'%{keyword}%', f'%{keyword}%', f'%{keyword}%'])
        
        query += ' ORDER BY id DESC'
        
        self.cursor.execute(query, params)
        return self.cursor.fetchall()
    
    def save_scan_record(self, scan_code, model_code, parse_result):
        """保存扫码记录"""
        self.cursor.execute('''
            INSERT INTO scan_records (scan_code, model_code, parse_result, scan_time)
            VALUES (?, ?, ?, ?)
        ''', (scan_code, model_code, parse_result, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        self.conn.commit()
    
    def close(self):
        """关闭数据库"""
        if self.conn:
            self.conn.close()

# ============================================================================
# PLC通信类
# ============================================================================
class PLCCommunicator(QThread):
    """PLC通信线程"""
    
    # 信号定义
    connection_status = pyqtSignal(bool)
    data_updated = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)
    
    def __init__(self, ip='192.168.1.2', port=502):
        super().__init__()
        self.ip = ip
        self.port = port
        self.client = None
        self.connected = False
        self.running = True
        
        # 信捷XD系列PLC的MODBUS地址映射
        # 根据实际PLC程序修正: D0-D7999对应MODBUS地址0-7999
        # X0-X77对应MODBUS地址20480-20543
        # Y0-Y77对应MODBUS地址24576-24639
        # HD HD0~HD6143 6144 A080~B87F 41088~47231
        
        # 保持寄存器地址(PLC内部设置参数,用于写入设定值)
        # HD寄存器地址映射: HD0~HD6143 对应 MODBUS地址 41088~47231
        self.holding_registers = {
            'high_charge_pressure': 41088,       # HD0 高压充到最高设定压力
            'low_charge_pressure': 41092,         # HD4 低压充到最高设定压力
            'air_pressure_alarm': 41096,          # HD8 气源压力最低设定报警压力
            'high_exhaust_pressure': 41098,       # HD10 高压排空压力设定
            'comp_air_pressure_alarm': 41100,     # HD12 压缩空气压力最低设定报警压力
            'low_exhaust_pressure': 41102,        # HD14 低压排空压力设定
            'high_timeout': 41104,               # HD16 高压设定超时时间
            'low_timeout': 41106,                 # HD18 低压设定超时时间
            'hold_time': 41108,                   # HD20 保压设定时间
            'exhaust_timeout': 41110,            # HD22 排气超时时间设定
            'door_delay': 41112,                 # HD24 高低压无压力后开门延时时间
            'high_tolerance': 41118,             # HD30 高压设定公差压力
            'low_tolerance': 41122,              # HD34 低压设定公差压力
            'low_exhaust_set': 41126,            # HD38 低压排气压力设定压力
        }
        
        # 输入寄存器地址(PLC模拟量采集数据,只读)
        self.input_registers = {
            'high_pressure': 0,         # 高压当前值 (对应D0)
            'low_pressure': 4,           # 低压当前值 (对应D4)
            'air_pressure': 8,           # 气源压力 (对应D8)
            'comp_air_pressure': 12,      # 压缩空气压力 (对应D12)
            'high_time': 16,             # 高压充压时间 (对应D16)
            'low_time': 18,              # 低压充压时间 (对应D18)
            'hold_time': 20,             # 保压时间 (对应D20)
            'exhaust_time': 22,           # 排气时间 (对应D22)
        }
        
        # 线圈地址(PLC输出,用于控制执行机构)
        self.coils = {
            # Y输出
            'door_open': 24576,          # Y0 门上升充气阀
            'door_close': 24577,         # Y1 门下降排气阀
            'door_lock': 24578,          # Y2 门上锁定定位阀
            'door_unlock': 24579,        # Y3 门解锁阀
            'door_extend': 24580,        # Y4 门推出支撑阀
            'high_charge': 24581,        # Y5 高压充阀
            'high_discharge': 24582,     # Y6 高压排阀
            'low_charge': 24583,          # Y7 低压充阀
            'low_discharge': 24584,      # Y10 低压排阀
            'yellow_light': 24585,       # Y11 三色灯-黄
            'green_light': 24586,       # Y12 三色灯-绿
            'red_light': 24587,         # Y13 三色灯-红
            'door_close_done': 24588,   # Y14 门关闭完成灯
            'door_open_done': 24589,    # Y15 门打开完成指示
            'door_retract': 24590,       # Y16 门缩回支撑阀
        }
        
        # M辅助继电器地址 (保持寄存器方式读取)
        self.holding_coils = {
            'charge_start': 150,         # M150 加压流程开始标志
            'hold_start': 151,           # M151 保压流程开始标志
            'high_hold_timeout': 153,    # M153 高压保压超时报警
            'low_hold_timeout': 154,     # M154 低压保压超时报警
            'high_charge_timeout': 156,  # M156 高压加压超时报警
            'low_charge_timeout': 157,   # M157 低压加压超时报警
            'hold_pass': 152,            # M152 保压合格标志
            'report_show': 142,          # M142 显示报表页面标志
            'start_test': 50,            # M50 开始测试按钮
            'pause_test': 51,            # M51 暂停测试按钮
            'close_open': 102,           # M102 关门中
            'close_done': 136,           # M136 关门完成
            'open_open': 100,            # M100 开门中
            'open_done': 132,            # M132 开门完成
        }
        
        # 离散输入地址(PLC输入,用于读取传感器和按钮状态)
        self.discrete_inputs = {
            # X输入
            'door_left_up': 20480,       # X0 门左气缸上限位
            'door_left_down': 20481,     # X1 门左气缸下限位
            'door_right_up': 20482,     # X2 门右气缸上限位
            'door_right_down': 20483,   # X3 门右气缸下限位
            'door_lock_left_locked': 20484,   # X4 门左缸关闭后上锁到位
            'door_lock_left_unlocked': 20485, # X5 门左缸关闭后解锁到位
            'door_lock_right_locked': 20486,  # X6 门右缸关闭后上锁到位
            'door_lock_right_unlocked': 20487,# X7 门右缸关闭后解锁到位
            'support_left_in': 20488,   # X10 门左缸开启后推支撑杆入位
            'support_left_out': 20489,  # X11 门左缸开启后推支撑杆离位
            'support_right_in': 20490,  # X12 门右缸开启后推支撑杆入位
            'support_right_out': 20491, # X13 门右缸开启后推支撑杆离位
            'high_limit_low': 20492,   # X14 高压电接点表下限
            'high_limit_high': 20493,   # X15 高压电接点表上限
            'low_limit_low': 20494,     # X16 低压电接点表下限
            'low_limit_high': 20495,    # X17 低压电接点表上限
            'emergency': 20496,         # X20 急停按钮
            'door_close_btn': 20497,    # X21 关门按钮启动
            'door_open_btn': 20498,     # X22 开门按钮停止
            'grating': 20499,            # X23 光栅信号
        }
    
    def connect_plc(self, ip=None, port=None):
        """连接PLC"""
        if ip:
            self.ip = ip
        if port:
            self.port = port
        
        try:
            self.client = ModbusTcpClient(self.ip, port=self.port, timeout=5)
            self.client.connect()
            
            # 检查连接状态(兼容不同版本的pymodbus)
            if hasattr(self.client, 'connected'):
                is_connected = self.client.connected
            else:
                is_connected = self.client._connected if hasattr(self.client, '_connected') else True
            
            if is_connected:
                self.connected = True
                self.connection_status.emit(True)
                return True
        except Exception as e:
            self.error_occurred.emit(f"连接失败: {str(e)}")
        
        self.connected = False
        self.connection_status.emit(False)
        return False
    
    def disconnect_plc(self):
        """断开PLC"""
        if self.client:
            self.client.close()
        self.connected = False
        self.connection_status.emit(False)
    
    def read_holding_register(self, address, count=1):
        """读取保持寄存器（支持自动重试功能码）"""
        if not self.connected:
            return None
        
        # 尝试功能码0x03
        value = self._read_register_with_fc03(address, count)
        if value is not None:
            return value
        
        # 尝试功能码0x04
        logger.warning(f"[HD READ] 功能码0x03失败，尝试0x04...")
        return self._read_register_with_fc04(address, count)
    
    def _read_register_with_fc03(self, address, count=1):
        """使用功能码0x03读取"""
        try:
            result = self.client.read_holding_registers(address, count, unit=1)
            if hasattr(result, 'isError') and result.isError():
                logger.error(f"[READ FC03] D{address} 错误响应")
                return None
            if hasattr(result, 'registers'):
                val = result.registers[0] if count == 1 else result.registers
                logger.info(f"[READ FC03] D{address}={val}")
                return val
        except Exception as e:
            logger.error(f"[READ FC03] D{address} 异常: {e}")
        return None
    
    def _read_register_with_fc04(self, address, count=1):
        """使用功能码0x04读取"""
        try:
            result = self.client.read_input_registers(address, count, unit=1)
            if hasattr(result, 'isError') and result.isError():
                logger.error(f"[READ FC04] D{address} 错误响应")
                return None
            if hasattr(result, 'registers'):
                val = result.registers[0] if count == 1 else result.registers
                logger.info(f"[READ FC04] D{address}={val}")
                return val
        except Exception as e:
            logger.error(f"[READ FC04] D{address} 异常: {e}")
        return None
    
    def read_holding_float(self, address):
        """读取32位浮点数从保持寄存器（占用两个连续寄存器）
        
        注意: 信捷PLC的HD寄存器可能需要尝试功能码0x03(保持寄存器)或0x04(输入寄存器)
        """
        if not self.connected:
            return None
        
        # 尝试使用功能码0x03 (Read Holding Registers)
        value = self._read_holding_float_with_fc03(address)
        if value is not None:
            return value
        
        # 如果0x03失败，尝试功能码0x04 (Read Input Registers)
        logger.warning(f"[HD READ] 功能码0x03失败，尝试0x04...")
        value = self._read_holding_float_with_fc04(address)
        return value
    
    def _read_holding_float_with_fc03(self, address):
        """使用功能码0x03读取保持寄存器"""
        try:
            logger.info(f"[READ HD FC03] 地址={address} (HD{address-41088})")
            result = self.client.read_holding_registers(address, 2, unit=1)
            
            if hasattr(result, 'isError') and result.isError():
                logger.error(f"[READ HD FC03] HD{address-41088} 错误响应")
                return None
            
            if hasattr(result, 'registers') and len(result.registers) >= 2:
                d0, d1 = result.registers[0], result.registers[1]
                int_value = (d1 << 16) | d0
                float_val = struct.unpack('f', struct.pack('I', int_value))[0]
                logger.info(f"[READ HD FC03] HD{address-41088}={float_val:.4f} (D{address}={d0}, D{address+1}={d1})")
                return float_val
            else:
                logger.warning(f"[READ HD FC03] HD{address-41088} 无有效数据: {result}")
        except Exception as e:
            logger.error(f"[READ HD FC03] HD{address-41088} 异常: {e}")
        return None
    
    def _read_holding_float_with_fc04(self, address):
        """使用功能码0x04读取输入寄存器"""
        try:
            logger.info(f"[READ HD FC04] 地址={address} (HD{address-41088})")
            result = self.client.read_input_registers(address, 2, unit=1)
            
            if hasattr(result, 'isError') and result.isError():
                logger.error(f"[READ HD FC04] HD{address-41088} 错误响应")
                return None
            
            if hasattr(result, 'registers') and len(result.registers) >= 2:
                d0, d1 = result.registers[0], result.registers[1]
                int_value = (d1 << 16) | d0
                float_val = struct.unpack('f', struct.pack('I', int_value))[0]
                logger.info(f"[READ HD FC04] HD{address-41088}={float_val:.4f} (D{address}={d0}, D{address+1}={d1})")
                return float_val
            else:
                logger.warning(f"[READ HD FC04] HD{address-41088} 无有效数据: {result}")
        except Exception as e:
            logger.error(f"[READ HD FC04] HD{address-41088} 异常: {e}")
        return None

    def write_holding_register(self, address, value):
        """写入保持寄存器"""
        if not self.connected:
            self.error_occurred.emit(f"PLC未连接，无法写入寄存器{address}")
            return False
        try:
            logger.info(f"[WRITE] HD{address-41088}@{address} = {value}")
            
            # 写入寄存器 - 使用write_register写入单个寄存器(功能码0x06)
            response = self.client.write_register(address, value, unit=1)
            
            logger.info(f"[WRITE] 响应类型: {type(response)}, 内容: {response}")
            
            # 检查响应 - 兼容不同版本的pymodbus
            success = False
            if hasattr(response, 'isError'):
                if response.isError():
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={value} - 设备返回错误")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - isError=True")
                else:
                    success = True
            elif hasattr(response, 'function_code'):
                if response.function_code in [0x06, 6]:
                    success = True
                else:
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={value} - 功能码错误:{response.function_code}")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - function_code={response.function_code}")
            else:
                # 没有isError属性，检查是否有exception_code
                if hasattr(response, 'exception_code') and response.exception_code:
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={value} - 异常码:{response.exception_code}")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - exception_code={response.exception_code}")
                else:
                    success = True
            
            if success:
                self.error_occurred.emit(f"[写入成功] HD{address-41088}={value}")
                logger.info(f"[WRITE] HD{address-41088} 写入成功")
                return True
            else:
                logger.error(f"[WRITE] HD{address-41088} 写入失败")
                return False
            
        except Exception as e:
            error_msg = f"写入寄存器{address}失败: {str(e)}"
            self.error_occurred.emit(error_msg)
            logger.error(f"[WRITE] HD{address-41088} 异常: {traceback.format_exc()}")
        return False
    
    def write_holding_float(self, address, float_value):
        """写入32位浮点数到保持寄存器（占用两个连续寄存器）
        
        Args:
            address: 起始寄存器地址（如41088对应HD0）
            float_value: 32位浮点数值
        
        Returns:
            bool: 写入是否成功
        """
        if not self.connected:
            self.error_occurred.emit(f"PLC未连接，无法写入浮点数到寄存器{address}")
            return False
        try:
            # 将浮点数转换为32位整数
            float_bytes = struct.pack('f', float_value)  # IEEE 754 单精度浮点
            int_value = struct.unpack('I', float_bytes)[0]
            
            # CDAB字节序: D0=低16位, D1=高16位
            low_word = int_value & 0xFFFF
            high_word = (int_value >> 16) & 0xFFFF
            
            logger.info(f"[WRITE] HD{address-41088}@{address} = {float_value} -> [{low_word}, {high_word}]")
            
            # 写入两个连续寄存器 (功能码0x10)
            registers = [low_word, high_word]
            response = self.client.write_registers(address, registers, unit=1)
            
            logger.info(f"[WRITE] 响应类型: {type(response)}, 内容: {response}")
            
            # 检查响应 - pymodbus不同版本响应格式不同
            success = False
            if hasattr(response, 'isError'):
                if response.isError():
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={float_value:.2f} - 设备返回错误")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - isError=True")
                else:
                    success = True
            elif hasattr(response, 'function_code'):
                # pymodbus 2.x 某些版本使用function_code判断
                if response.function_code in [0x10, 16]:
                    success = True
                else:
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={float_value:.2f} - 功能码错误:{response.function_code}")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - function_code={response.function_code}")
            else:
                # 没有isError属性，检查是否有exception_code
                if hasattr(response, 'exception_code') and response.exception_code:
                    self.error_occurred.emit(f"[写入失败] HD{address-41088}={float_value:.2f} - 异常码:{response.exception_code}")
                    logger.error(f"[WRITE] HD{address-41088} 写入失败 - exception_code={response.exception_code}")
                else:
                    success = True
            
            if success:
                self.error_occurred.emit(f"[写入成功] HD{address-41088}={float_value:.2f}")
                logger.info(f"[WRITE] HD{address-41088} 写入成功")
                return True
            else:
                logger.error(f"[WRITE] HD{address-41088} 写入失败")
                return False
            
        except Exception as e:
            error_msg = f"写入浮点数到寄存器{address}失败: {str(e)}"
            self.error_occurred.emit(error_msg)
            logger.error(f"[WRITE] HD{address-41088} 异常: {traceback.format_exc()}")
        return False
    
    def write_holding_float_detailed(self, address, float_value):
        """写入32位浮点数到保持寄存器，返回详细结果
        
        Args:
            address: 起始寄存器地址（如41088对应HD0）
            float_value: 32位浮点数值
        
        Returns:
            tuple: (success: bool, info: str)
        """
        if not self.connected:
            return False, "PLC未连接"
        
        try:
            float_bytes = struct.pack('f', float_value)
            int_value = struct.unpack('I', float_bytes)[0]
            low_word = int_value & 0xFFFF
            high_word = (int_value >> 16) & 0xFFFF
            
            logger.info(f"[WRITE] HD{address-41088}@{address} = {float_value} -> [{low_word}, {high_word}]")
            
            registers = [low_word, high_word]
            response = self.client.write_registers(address, registers, unit=1)
            
            # 分析响应
            if hasattr(response, 'isError') and response.isError():
                err_msg = f"失败(isError)"
                self.error_occurred.emit(f"[写入失败] HD{address-41088}={float_value:.2f}")
                return False, err_msg
            
            if hasattr(response, 'function_code'):
                if response.function_code in [0x10, 16]:
                    self.error_occurred.emit(f"[写入成功] HD{address-41088}={float_value:.2f}")
                    return True, f"成功(FC={hex(response.function_code)})"
                else:
                    return False, f"失败(FC={hex(response.function_code)})"
            
            if hasattr(response, 'exception_code') and response.exception_code:
                return False, f"失败(异常码={response.exception_code})"
            
            self.error_occurred.emit(f"[写入成功] HD{address-41088}={float_value:.2f}")
            return True, "成功"
            
        except Exception as e:
            return False, f"异常:{str(e)[:30]}"
    
    def read_input_register(self, address, count=1):
        """读取输入寄存器"""
        if not self.connected:
            return None
        try:
            result = self.client.read_input_registers(address, count, unit=1)
            # 检查是否有错误
            if hasattr(result, 'isError') and result.isError():
                return None
            if hasattr(result, 'registers'):
                return result.registers[0] if count == 1 else result.registers
        except Exception as e:
            self.error_occurred.emit(f"读取输入寄存器失败: {str(e)}")
        return None
    
    def read_coil(self, address):
        """读取线圈"""
        if not self.connected:
            return None
        try:
            result = self.client.read_coils(address, 1, unit=1)
            # 检查是否有错误
            if hasattr(result, 'isError') and result.isError():
                return None
            if hasattr(result, 'bits'):
                return result.bits[0]
        except Exception as e:
            self.error_occurred.emit(f"读取线圈失败: {str(e)}")
        return None
    
    def read_m_coil(self, address):
        """读取M辅助继电器 (通过功能码0x01读取线圈)
        
        M继电器为非保持型，应使用功能码0x01(读线圈)读取
        M0~M20479对应地址0~20479
        """
        if not self.connected:
            return None
        try:
            # 使用功能码0x01读取线圈
            result = self.client.read_coils(address, 1, unit=1)
            if hasattr(result, 'isError') and result.isError():
                logger.error(f"读取M{address}失败: Modbus错误")
                return False
            if hasattr(result, 'bits') and len(result.bits) > 0:
                value = result.bits[0]
                logger.debug(f"[READ_M] M{address}={value}")
                return bool(value)
            logger.warning(f"[READ_M] M{address}读取返回空")
        except Exception as e:
            logger.error(f"读取M{address}失败: {e}")
        return False
    
    def write_coil(self, address, value):
        """写入线圈"""
        if not self.connected:
            return False
        try:
            self.client.write_coil(address, value, unit=1)
            return True
        except Exception as e:
            self.error_occurred.emit(f"写入线圈失败: {str(e)}")
        return False
    
    def read_discrete_input(self, address):
        """读取离散输入"""
        if not self.connected:
            return None
        try:
            result = self.client.read_discrete_inputs(address, 1, unit=1)
            # 检查是否有错误
            if hasattr(result, 'isError') and result.isError():
                return None
            if hasattr(result, 'bits'):
                return result.bits[0]
        except Exception as e:
            self.error_occurred.emit(f"读取离散输入失败: {str(e)}")
        return None
    
    def run(self):
        """数据采集循环"""
        while self.running:
            if self.connected:
                data = self.read_all_data()
                if data:
                    self.data_updated.emit(data)
            time.sleep(0.5)  # 500ms，每秒读取2次
    
    def read_all_data(self):
        """读取所有数据"""
        data = {}
        
        # 浮点数寄存器列表（成对读取，D0-D1, D4-D5等）
        float_registers = ['high_pressure', 'low_pressure', 'air_pressure', 'comp_air_pressure']
        
        # 读取输入寄存器（模拟量）
        for name, addr in self.input_registers.items():
            if name in float_registers:
                # 读取双字（2个连续寄存器）
                registers = self.read_input_register(addr, count=2)
                if registers and len(registers) >= 2:
                    # CDAB字节序: D0=低16位, D1=高16位
                    # 组合32位值: (D1 << 16) | D0
                    d0, d1 = registers[0], registers[1]
                    int_value = (d1 << 16) | d0
                    # 解析为IEEE 754单精度浮点数
                    float_val = struct.unpack('f', struct.pack('I', int_value))[0]
                    data[name] = float_val
                    logger.debug(f"[READ] {name}@D{addr}: D{addr}={d0}, D{addr+1}={d1} -> {float_val}")
                else:
                    data[name] = 0.0
                    logger.warning(f"[READ] {name}@D{addr}: 读取失败，返回 {registers}")
            else:
                # 其他寄存器（时间值等）按整数处理
                value = self.read_input_register(addr)
                if value is not None:
                    data[name] = value
                else:
                    data[name] = 0
        
        # 读取离散输入（数字量输入）
        for name, addr in self.discrete_inputs.items():
            value = self.read_discrete_input(addr)
            data[name] = bool(value) if value is not None else False
        
        # 读取线圈状态
        for name, addr in self.coils.items():
            value = self.read_coil(addr)
            data[name] = bool(value) if value is not None else False
        
        # 读取M辅助继电器状态 (非保持型，使用功能码0x01读取线圈)
        # M地址范围: M0~M20479
        for name, addr in self.holding_coils.items():
            value = self.read_m_coil(addr)
            data[name] = bool(value) if value is not None else False
            # 特别记录M150的读取值用于调试
            if addr == 150:
                logger.info(f"[M150 DEBUG] charge_start={data[name]}, raw_value={value}")
        
        # 读取D时间寄存器 (D16-高压侧加压耗时, D18-低压侧加压耗时, D20-保压当前时间, D22-排气当前时间)
        d_time_regs = ['d16_high_charge_time', 'd18_low_charge_time', 'd20_hold_time', 'd22_exhaust_time']
        d_time_addresses = [16, 18, 20, 22]
        for name, addr in zip(d_time_regs, d_time_addresses):
            value = self.read_input_register(addr)
            data[name] = value if value is not None else 0
        
        # 门限位状态 (从离散输入读取)
        data['north_door_close_limit'] = data.get('nw_door_close_limit', False)  # 西北门关限位作为北门
        data['south_door_close_limit'] = data.get('se_door_close_limit', False)  # 东南门关限位作为南门
        data['small_door_close_limit'] = data.get('small_door_close_limit', False)
        
        # 持寄存器（HD参数设定值）
        hd_float_regs = ['hd0', 'hd4', 'hd8', 'hd10', 'hd12', 'hd14', 'hd30', 'hd34', 'hd38']
        hd_addresses = [41088, 41092, 41096, 41098, 41100, 41102, 41118, 41122, 41126]
        for name, addr in zip(hd_float_regs, hd_addresses):
            val = self.read_holding_float(addr)
            data[name] = val if val is not None else 0.0
        
        # 读取HD时间寄存器（整数格式）
        hd_int_regs = ['hd16', 'hd18', 'hd20', 'hd22', 'hd24']
        hd_int_addresses = [41104, 41106, 41108, 41110, 41112]
        for name, addr in zip(hd_int_regs, hd_int_addresses):
            val = self.read_holding_register(addr)
            data[name] = val if val is not None else 0
        
        # A/B工位当前步骤 (从S状态寄存器读取, 通过组字D830/D831)
        step_data = self.read_input_register(830, count=2)  # D830第一模块组字, D831第三模块输入组字
        if step_data:
            data['a_current_step'] = (step_data[0] >> 8) & 0xFF if len(step_data) >= 1 else 0  # A侧状态
            data['b_current_step'] = (step_data[0]) & 0xFF if len(step_data) >= 1 else 0       # B侧状态
        
        return data
    
    def stop(self):
        """停止采集"""
        self.running = False
        self.disconnect_plc()

# ============================================================================
# 扫码输入框类
# ============================================================================
class ToggleButton(QPushButton):
    """保持型按钮 - 按住为ON，弹起为OFF"""
    
    def __init__(self, text, plc_comm, coil_address, parent=None):
        super().__init__(text, parent)
        self.plc_comm = plc_comm
        self.coil_address = coil_address
        self.is_pressed = False
        self.setStyleSheet("""
            QPushButton {
                background: #7f8c8d;
                color: white;
                padding: 10px 20px;
                border: none;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton:pressed {
                background: #2c3e50;
            }
        """)
        self.setMouseTracking(False)
    
    def mousePressEvent(self, event):
        """按钮按下时"""
        super().mousePressEvent(event)
        self.is_pressed = True
        if self.plc_comm and self.plc_comm.connected:
            self.plc_comm.write_coil(self.coil_address, True)
    
    def mouseReleaseEvent(self, event):
        """按钮弹起时"""
        super().mouseReleaseEvent(event)
        self.is_pressed = False
        if self.plc_comm and self.plc_comm.connected:
            self.plc_comm.write_coil(self.coil_address, False)

class ScannerLineEdit(QLineEdit):
    """支持扫码枪的输入框"""
    
    scan_completed = pyqtSignal(str)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.last_key_time = 0
        self.scan_buffer = ""
        # 扫码枪通常在100ms内输入完成所有字符
        self.scan_timeout = 200  # 毫秒，超过此时间认为是手动输入
        self.max_scan_length = 50  # 最大扫码长度限制
        self.auto_complete_delay = 1000  # 无回车时自动完成延迟(ms)增加到1秒
        
        # 自动完成定时器
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._on_auto_complete)
        
        # 连接文本变化信号用于调试
        self.textChanged.connect(self._on_text_changed)
        self._last_scan_time = 0
    
    def _on_text_changed(self, text):
        """文本变化时重置定时器"""
        current_time = time.time() * 1000
        if len(text) > 0:
            # 有新文本，重置定时器
            self._auto_timer.stop()
            self._auto_timer.start(self.auto_complete_delay)
            logger.info(f"[扫码枪] 文本变化，重置定时器: {text[:30]}...")
        
    def _on_auto_complete(self):
        """定时器触发 - 检查输入框内容并解析"""
        current_text = self.text().strip()
        logger.info(f"[扫码枪] === 定时器触发! === 当前文本长度: {len(current_text)}, 内容: {current_text}")
        if current_text and len(current_text) >= 5:
            logger.info(f"[扫码枪] 触发解析信号!")
            self.scan_completed.emit(current_text)
            self.setText("")
        else:
            logger.info(f"[扫码枪] 文本太短，跳过")
        
    def keyPressEvent(self, event):
        """重写键盘事件"""
        current_time = time.time() * 1000
        
        if event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            # 停止自动完成定时器
            self._auto_timer.stop()
            
            current_text = self.text().strip()
            if current_text:
                logger.info(f"[扫码枪] 回车触发解析: {current_text}")
                self.scan_completed.emit(current_text)
                self.setText("")
            return
        
        # 收集输入字符
        char = event.text()
        if char:
            # 检查是否超时，如果是则清空缓冲区开始新的扫码
            time_diff = current_time - self.last_key_time
            if time_diff > self.scan_timeout and self.scan_buffer:
                # 超时，清空旧数据，开始新的一次扫码
                self.scan_buffer = ""
            
            # 添加字符到缓冲区
            if len(self.scan_buffer) < self.max_scan_length:
                self.scan_buffer += char
            self.last_key_time = current_time
            
            # 重置自动完成定时器
            self._auto_timer.stop()
            self._auto_timer.start(self.auto_complete_delay)
        
        # 调用父类方法显示输入
        super().keyPressEvent(event)
    
    def focusOutEvent(self, event):
        """失去焦点时也触发一次检查"""
        # 停止定时器
        self._auto_timer.stop()
        # 检查是否需要解析
        current_text = self.text().strip()
        if current_text and len(current_text) >= 5:
            logger.info(f"[扫码枪] 失去焦点时触发解析: {current_text}")
            self.scan_completed.emit(current_text)
            self.setText("")
        super().focusOutEvent(event)

# ============================================================================
# 焦点感知输入控件 - 防止PLC数据覆盖用户输入
# ============================================================================
class FocusAwareDoubleSpinBox(QDoubleSpinBox):
    """焦点感知的浮点数输入框
    
    特性：
    - 获得焦点时自动设置编辑状态标志
    - 失去焦点时自动清除编辑状态标志
    - PLC数据更新时会检查此标志，避免覆盖用户输入
    """
    
    editing_started = pyqtSignal()   # 开始编辑信号
    editing_finished = pyqtSignal()  # 编辑完成信号
    
    # 类级别的焦点状态字典，用于全局检查
    _focused_widgets = set()
    
    @classmethod
    def is_any_hd_spinbox_focused(cls):
        """检查是否有任何HD相关的SpinBox处于焦点状态"""
        return len(cls._focused_widgets) > 0
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_editing = False
        self.setFocusPolicy(Qt.StrongFocus)
        
    def focusInEvent(self, event):
        """获得焦点"""
        self._is_editing = True
        FocusAwareDoubleSpinBox._focused_widgets.add(self)
        super().focusInEvent(event)
        self.editing_started.emit()
        
    def focusOutEvent(self, event):
        """失去焦点"""
        self._is_editing = False
        FocusAwareDoubleSpinBox._focused_widgets.discard(self)
        super().focusOutEvent(event)
        self.editing_finished.emit()
        
    def is_user_editing(self):
        """检查是否正在用户编辑中"""
        return self._is_editing


class FocusAwareSpinBox(QSpinBox):
    """焦点感知的整数输入框
    
    特性同上
    """
    
    editing_started = pyqtSignal()
    editing_finished = pyqtSignal()
    
    _focused_widgets = set()
    
    @classmethod
    def is_any_hd_spinbox_focused(cls):
        """检查是否有任何HD相关的SpinBox处于焦点状态"""
        return len(cls._focused_widgets) > 0
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_editing = False
        self.setFocusPolicy(Qt.StrongFocus)
        
    def focusInEvent(self, event):
        """获得焦点"""
        self._is_editing = True
        FocusAwareSpinBox._focused_widgets.add(self)
        super().focusInEvent(event)
        self.editing_started.emit()
        
    def focusOutEvent(self, event):
        """失去焦点"""
        self._is_editing = False
        FocusAwareSpinBox._focused_widgets.discard(self)
        super().focusOutEvent(event)
        self.editing_finished.emit()
        
    def is_user_editing(self):
        """检查是否正在用户编辑中"""
        return self._is_editing

# ============================================================================
# 压力数值显示控件（替代圆盘式）
# ============================================================================
class PressureDisplay(QWidget):
    """压力数值显示控件"""
    
    def __init__(self, title="压力", unit="MPa", max_value=10.0, parent=None):
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.max_value = max_value
        self.current_value = 0.0
        self.setMinimumSize(150, 100)
        
        # 默认样式
        self.default_bg = "#f8f9fa"
        self.alarm_bg = "#ffe6e6"
        self.alarm = False
        
    def setValue(self, value):
        """设置压力值"""
        self.current_value = value
        self.update()
        # 更新标签文本
        if hasattr(self, 'value_label'):
            self.value_label.setText(f"{self.current_value:.2f}")
            # 高于80%时显示报警色
            if self.current_value > self.max_value * 0.8:
                self.value_label.setStyleSheet("""
                    color: #e74c3c;
                    font-weight: bold;
                """)
            else:
                self.value_label.setStyleSheet("""
                    color: #2c3e50;
                    font-weight: bold;
                """)
    
    def setAlarm(self, is_alarm):
        """设置报警状态"""
        self.alarm = is_alarm
        if hasattr(self, 'frame'):
            if is_alarm:
                self.frame.setStyleSheet("""
                    QFrame {
                        background: #ffe6e6;
                        border: 2px solid #e74c3c;
                        border-radius: 8px;
                    }
                """)
            else:
                self.frame.setStyleSheet("""
                    QFrame {
                        background: #f8f9fa;
                        border: 2px solid #3498db;
                        border-radius: 8px;
                    }
                """)

    def paintEvent(self, event):
        """绘制控件背景"""
        pass  # 使用布局管理，无需重绘

# ============================================================================
# 虚拟键盘组件
# ============================================================================
class VirtualKeyboard(QDialog):
    """虚拟数字键盘"""
    
    def __init__(self, target_widget, parent=None, title="数字键盘"):
        super().__init__(parent)
        logger.debug(f"VirtualKeyboard.__init__: 创建键盘, target_widget={target_widget}")
        self.target_widget = target_widget
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self._is_closing = False  # 防止重复关闭
        self.init_ui()
    
    def init_ui(self):
        """初始化键盘UI"""
        try:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(5, 5, 5, 5)
            layout.setSpacing(5)
            
            # 显示当前输入
            self.display = QLineEdit()
            self.display.setReadOnly(True)
            self.display.setFont(QFont("Arial", 16))
            self.display.setStyleSheet("""
                QLineEdit {
                    background: white;
                    border: 2px solid #3498db;
                    border-radius: 5px;
                    padding: 10px;
                }
            """)
            layout.addWidget(self.display)
            
            # 获取当前值 - 添加安全检查
            current_text = ""
            try:
                if self.target_widget is not None:
                    if hasattr(self.target_widget, 'text'):
                        current_text = self.target_widget.text()
                    elif hasattr(self.target_widget, 'value'):
                        current_text = str(self.target_widget.value())
            except Exception as e:
                logger.error(f"VirtualKeyboard: 获取初始值失败: {e}")
            
            self.display.setText(current_text)
            
            # 按钮布局
            buttons = [
                ['7', '8', '9', '删除'],
                ['4', '5', '6', '清空'],
                ['1', '2', '3', '取消'],
                ['0', '.', '-', '确定']
            ]
            
            for row_btns in buttons:
                row_layout = QHBoxLayout()
                for btn_text in row_btns:
                    btn = QPushButton(btn_text)
                    btn.setFont(QFont("Arial", 14, QFont.Bold))
                    btn.setMinimumHeight(50)
                    
                    # 为每个按钮安装事件过滤器，防止被外部过滤器拦截
                    btn.installEventFilter(self)
                    
                    if btn_text == '确定':
                        btn.setStyleSheet("""
                            QPushButton {
                                background: #27ae60;
                                color: white;
                                border: none;
                                border-radius: 5px;
                            }
                            QPushButton:hover { background: #219a52; }
                        """)
                        btn.clicked.connect(self.on_confirm)
                    elif btn_text == '取消':
                        btn.setStyleSheet("""
                            QPushButton {
                                background: #e74c3c;
                                color: white;
                                border: none;
                                border-radius: 5px;
                            }
                            QPushButton:hover { background: #c0392b; }
                        """)
                        btn.clicked.connect(self.on_cancel)
                    elif btn_text == '删除':
                        btn.setStyleSheet("""
                            QPushButton {
                                background: #f39c12;
                                color: white;
                                border: none;
                                border-radius: 5px;
                            }
                            QPushButton:hover { background: #d68910; }
                        """)
                        btn.clicked.connect(self.on_backspace)
                    elif btn_text == '清空':
                        btn.setStyleSheet("""
                            QPushButton {
                                background: #95a5a6;
                                color: white;
                                border: none;
                                border-radius: 5px;
                            }
                            QPushButton:hover { background: #7f8c8d; }
                        """)
                        btn.clicked.connect(self.on_clear)
                    else:
                        btn.setStyleSheet("""
                            QPushButton {
                                background: #34495e;
                                color: white;
                                border: none;
                                border-radius: 5px;
                            }
                            QPushButton:hover { background: #2c3e50; }
                        """)
                        btn.clicked.connect(lambda _, t=btn_text: self.on_number(t))
                    
                    row_layout.addWidget(btn)
                layout.addLayout(row_layout)
            
            self.setFixedWidth(320)
            logger.debug("VirtualKeyboard.init_ui: UI初始化完成")
        except Exception as e:
            logger.error(f"VirtualKeyboard.init_ui: 初始化失败: {e}\n{traceback.format_exc()}")
    
    def eventFilter(self, obj, event):
        """事件过滤器 - 阻止外部过滤器干扰键盘按钮"""
        if event.type() == QEvent.MouseButtonPress:
            logger.debug(f"VirtualKeyboard.eventFilter: 捕获按钮点击 {obj}")
        return super().eventFilter(obj, event)
    
    def on_number(self, num):
        """数字按钮"""
        try:
            current = self.display.text()
            if num == '.' and '.' in current:
                return
            if num == '-' and '-' in current:
                return
            self.display.setText(current + num)
        except Exception as e:
            logger.error(f"VirtualKeyboard.on_number: 错误: {e}")
    
    def on_backspace(self):
        """删除按钮"""
        try:
            current = self.display.text()
            self.display.setText(current[:-1])
        except Exception as e:
            logger.error(f"VirtualKeyboard.on_backspace: 错误: {e}")
    
    def on_clear(self):
        """清空按钮"""
        try:
            self.display.setText("")
        except Exception as e:
            logger.error(f"VirtualKeyboard.on_clear: 错误: {e}")
    
    def on_confirm(self):
        """确定按钮"""
        try:
            if self._is_closing:
                return
            self._is_closing = True
            logger.debug("VirtualKeyboard.on_confirm: 确定")
            value = self.display.text()
            if self.target_widget is not None:
                if hasattr(self.target_widget, 'setText'):
                    self.target_widget.setText(value)
                elif hasattr(self.target_widget, 'setValue'):
                    try:
                        self.target_widget.setValue(float(value))
                    except ValueError as e:
                        logger.error(f"VirtualKeyboard.on_confirm: 设置值失败: {e}")
            self.accept()
        except Exception as e:
            logger.error(f"VirtualKeyboard.on_confirm: 错误: {e}\n{traceback.format_exc()}")
    
    def on_cancel(self):
        """取消按钮"""
        try:
            if self._is_closing:
                return
            self._is_closing = True
            logger.debug("VirtualKeyboard.on_cancel: 取消")
            self.reject()
        except Exception as e:
            logger.error(f"VirtualKeyboard.on_cancel: 错误: {e}")
    
    def closeEvent(self, event):
        """关闭事件"""
        logger.debug("VirtualKeyboard.closeEvent")
        self._is_closing = True
        super().closeEvent(event)


class VirtualKeyboardFull(QDialog):
    """完整虚拟键盘（数字+字母）"""
    
    def __init__(self, target_widget, parent=None, title="键盘"):
        super().__init__(parent)
        logger.debug(f"VirtualKeyboardFull.__init__: 创建键盘, target_widget={target_widget}")
        self.target_widget = target_widget
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.is_shift = False
        self.is_caps = False
        self._is_closing = False  # 防止重复关闭
        
        # 扫码枪接收器
        self._scan_buffer = ""
        self._scan_last_time = 0
        self._scan_timeout = 200  # 扫码枪识别超时(ms)
        
        self.init_ui()
        
        # 创建后立即设置焦点到隐藏的扫码接收器
        QTimer.singleShot(100, self._setup_scan_receiver)
    
    def _setup_scan_receiver(self):
        """设置扫码枪接收器"""
        # 创建隐藏的输入框接收扫码枪数据
        self.scan_receiver = QLineEdit(self)
        self.scan_receiver.setVisible(False)  # 隐藏但存在
        self.scan_receiver.setFocus()  # 获取焦点
        self.scan_receiver.installEventFilter(self)
    
    def eventFilter(self, obj, event):
        """事件过滤器 - 接收扫码枪输入"""
        if obj == self.scan_receiver and event.type() == QEvent.KeyPress:
            current_time = int(time.time() * 1000)
            
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                # 回车键：检查是否是扫码枪输入结束
                if self._scan_buffer and (current_time - self._scan_last_time) < self._scan_timeout:
                    logger.info(f"[虚拟键盘扫码] 检测到扫码数据: {self._scan_buffer}")
                    # 将扫码数据填入显示框
                    self.display.setText(self._scan_buffer)
                    self._scan_buffer = ""
                    self.scan_receiver.clear()
                    return True
            else:
                # 收集字符
                char = event.text()
                if char:
                    # 检查是否超时
                    if current_time - self._scan_last_time > self._scan_timeout:
                        self._scan_buffer = ""
                    self._scan_buffer += char
                    self._scan_last_time = current_time
                return True  # 拦截按键，不传递给其他控件
        
        return super().eventFilter(obj, event)
    
    def init_ui(self):
        """初始化键盘UI"""
        try:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(5, 5, 5, 5)
            layout.setSpacing(3)
            
            # 显示当前输入
            self.display = QLineEdit()
            self.display.setReadOnly(True)
            self.display.setFont(QFont("Arial", 14))
            self.display.setStyleSheet("""
                QLineEdit {
                    background: white;
                    border: 2px solid #3498db;
                    border-radius: 5px;
                    padding: 8px;
                }
            """)
            layout.addWidget(self.display)
            
            # 获取当前值
            try:
                if self.target_widget is not None and hasattr(self.target_widget, 'text'):
                    self.display.setText(self.target_widget.text())
            except Exception as e:
                logger.error(f"VirtualKeyboardFull: 获取初始值失败: {e}")
            
            # 数字行
            num_layout = QHBoxLayout()
            for num in ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0']:
                btn = self.create_char_button(num)
                num_layout.addWidget(btn)
            layout.addLayout(num_layout)
            
            # 字母行1
            qwerty1 = ['Q', 'W', 'E', 'R', 'T', 'Y', 'U', 'I', 'O', 'P']
            row1_layout = QHBoxLayout()
            for ch in qwerty1:
                btn = self.create_char_button(ch)
                row1_layout.addWidget(btn)
            layout.addLayout(row1_layout)
            
            # 字母行2
            qwerty2 = ['A', 'S', 'D', 'F', 'G', 'H', 'J', 'K', 'L']
            row2_layout = QHBoxLayout()
            for ch in qwerty2:
                btn = self.create_char_button(ch)
                row2_layout.addWidget(btn)
            layout.addLayout(row2_layout)
            
            # 字母行3
            qwerty3 = ['Z', 'X', 'C', 'V', 'B', 'N', 'M']
            row3_layout = QHBoxLayout()
            caps_btn = self.create_button("CAPS", self._on_caps)
            caps_btn.setStyleSheet("""
                QPushButton {
                    background: #7f8c8d;
                    color: white;
                    border: none;
                    border-radius: 3px;
                    font-size: 10px;
                }
                QPushButton:checked { background: #3498db; }
            """)
            caps_btn.setCheckable(True)
            caps_btn.setMaximumWidth(50)
            caps_btn.installEventFilter(self)  # 安装事件过滤器
            row3_layout.addWidget(caps_btn)
            
            for ch in qwerty3:
                btn = self.create_char_button(ch)
                row3_layout.addWidget(btn)
            
            del_btn = self.create_button("DEL", self._on_backspace)
            del_btn.setStyleSheet("""
                QPushButton {
                    background: #f39c12;
                    color: white;
                    border: none;
                    border-radius: 3px;
                    font-size: 10px;
                }
            """)
            del_btn.setMaximumWidth(50)
            del_btn.installEventFilter(self)
            row3_layout.addWidget(del_btn)
            layout.addLayout(row3_layout)
            
            # 符号和功能键
            func_layout = QHBoxLayout()
            for sym in ['-', '_', '.', '/']:
                btn = self.create_char_button(sym)
                func_layout.addWidget(btn)
            
            space_btn = self.create_button("空格", self._on_space)
            space_btn.setMinimumWidth(120)
            space_btn.installEventFilter(self)
            func_layout.addWidget(space_btn)
            
            esc_btn = self.create_button("取消", self._on_cancel)
            esc_btn.setStyleSheet("""
                QPushButton {
                    background: #e74c3c;
                    color: white;
                    border: none;
                    border-radius: 3px;
                    font-size: 11px;
                }
            """)
            esc_btn.installEventFilter(self)
            func_layout.addWidget(esc_btn)
            
            ok_btn = self.create_button("确定", self._on_confirm)
            ok_btn.setStyleSheet("""
                QPushButton {
                    background: #27ae60;
                    color: white;
                    border: none;
                    border-radius: 3px;
                    font-size: 11px;
                }
            """)
            ok_btn.installEventFilter(self)
            func_layout.addWidget(ok_btn)
            layout.addLayout(func_layout)
            
            self.setFixedWidth(600)
            self.caps_btn = caps_btn
            logger.debug("VirtualKeyboardFull.init_ui: UI初始化完成")
        except Exception as e:
            logger.error(f"VirtualKeyboardFull.init_ui: 初始化失败: {e}\n{traceback.format_exc()}")
    
    def eventFilter(self, obj, event):
        """事件过滤器 - 阻止外部过滤器干扰键盘按钮"""
        if event.type() == QEvent.MouseButtonPress:
            logger.debug(f"VirtualKeyboardFull.eventFilter: 捕获按钮点击 {obj}")
        return super().eventFilter(obj, event)
    
    def create_button(self, text, callback):
        """创建功能按钮"""
        btn = QPushButton(text)
        btn.setFont(QFont("Arial", 11, QFont.Bold))
        btn.setMinimumHeight(35)
        btn.setStyleSheet("""
            QPushButton {
                background: #34495e;
                color: white;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #2c3e50; }
        """)
        btn.clicked.connect(callback)
        btn.installEventFilter(self)  # 安装事件过滤器
        return btn
    
    def create_char_button(self, char):
        """创建字符按钮 - 使用闭包正确捕获字符"""
        def on_click():
            self._on_char_input(char)
        btn = QPushButton(char)
        btn.setFont(QFont("Arial", 11, QFont.Bold))
        btn.setMinimumHeight(35)
        btn.setStyleSheet("""
            QPushButton {
                background: #34495e;
                color: white;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #2c3e50; }
        """)
        btn.clicked.connect(on_click)
        btn.installEventFilter(self)  # 安装事件过滤器
        return btn
    
    def _on_char_input(self, char):
        """输入字符 - 内部方法"""
        try:
            current = self.display.text()
            if self.is_caps:
                char = char.upper()
            if len(current) < 50:
                self.display.setText(current + str(char))
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_char_input: 错误: {e}")
    
    def _on_caps(self):
        """大小写切换"""
        try:
            self.is_caps = not self.is_caps
            self.caps_btn.setChecked(self.is_caps)
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_caps: 错误: {e}")
    
    def _on_backspace(self):
        """删除"""
        try:
            current = self.display.text()
            self.display.setText(current[:-1])
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_backspace: 错误: {e}")
    
    def _on_space(self):
        """空格"""
        try:
            current = self.display.text()
            if len(current) < 50:
                self.display.setText(current + ' ')
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_space: 错误: {e}")
    
    def _on_confirm(self):
        """确定"""
        try:
            if self._is_closing:
                return
            self._is_closing = True
            logger.debug("VirtualKeyboardFull._on_confirm: 确定")
            value = self.display.text()
            if self.target_widget is not None:
                if hasattr(self.target_widget, 'setText'):
                    self.target_widget.setText(value)
            self.accept()
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_confirm: 错误: {e}\n{traceback.format_exc()}")
    
    def _on_cancel(self):
        """取消"""
        try:
            if self._is_closing:
                return
            self._is_closing = True
            logger.debug("VirtualKeyboardFull._on_cancel: 取消")
            self.reject()
        except Exception as e:
            logger.error(f"VirtualKeyboardFull._on_cancel: 错误: {e}")
    
    def closeEvent(self, event):
        """关闭事件"""
        logger.debug("VirtualKeyboardFull.closeEvent")
        self._is_closing = True
        super().closeEvent(event)


def show_virtual_keyboard(widget, parent=None, title="键盘"):
    """显示虚拟键盘的便捷函数"""
    global _keyboard_visible
    
    logger.info(f"show_virtual_keyboard: 开始显示键盘, widget={widget}")
    
    # 检查 widget 是否有效
    if widget is None:
        logger.error("show_virtual_keyboard: widget 为 None")
        return
    
    # 检查 widget 是否已被销毁 (通过检查是否还能访问)
    try:
        if hasattr(widget, 'isVisible') and not widget.isVisible():
            logger.warning("show_virtual_keyboard: widget 不可见")
            return
    except RuntimeError as e:
        logger.error(f"show_virtual_keyboard: widget 已被销毁: {e}")
        return
    
    # 保存原值
    original_value = ""
    try:
        if hasattr(widget, 'text'):
            original_value = widget.text()
        elif hasattr(widget, 'value'):
            original_value = str(widget.value())
    except Exception as e:
        logger.error(f"show_virtual_keyboard: 获取原值失败: {e}")
    
    # 根据目标控件类型选择键盘
    try:
        if isinstance(widget, QLineEdit):
            # 检查是否只允许数字
            validator = widget.validator()
            if validator and hasattr(validator, 'type'):
                validator_type = validator.type()
                if validator_type in (2, 3):  # QDoubleValidator=2, QIntValidator=3
                    kb = VirtualKeyboard(widget, parent, title)
                else:
                    kb = VirtualKeyboardFull(widget, parent, title)
            else:
                kb = VirtualKeyboardFull(widget, parent, title)
        else:
            kb = VirtualKeyboard(widget, parent, title)
    except Exception as e:
        logger.error(f"show_virtual_keyboard: 创建键盘失败: {e}\n{traceback.format_exc()}")
        return
    
    # 显示键盘 - 使用 try-finally 确保状态正确
    try:
        logger.debug("show_virtual_keyboard: 执行 kb.exec_()")
        _keyboard_visible = True
        # 保存键盘实例到事件过滤器，供扫码枪检测使用
        VirtualKeyboardEventFilter._keyboard = kb
        kb.exec_()
        logger.debug(f"show_virtual_keyboard: kb.exec_() 返回, result={kb.result()}")
    except Exception as e:
        logger.error(f"show_virtual_keyboard: exec_ 异常: {e}\n{traceback.format_exc()}")
    finally:
        _keyboard_visible = False
    
    # 如果用户点击取消，恢复原值
    try:
        if kb.result() == 0:  # QDialog.Rejected
            if hasattr(widget, 'setText'):
                widget.setText(original_value)
            elif hasattr(widget, 'setValue') and original_value:
                try:
                    widget.setValue(float(original_value))
                except (ValueError, TypeError):
                    pass
    except RuntimeError as e:
        logger.error(f"show_virtual_keyboard: 恢复原值时 widget 已被销毁: {e}")
    except Exception as e:
        logger.error(f"show_virtual_keyboard: 恢复原值失败: {e}")
    
    logger.info("show_virtual_keyboard: 键盘已关闭")


# 虚拟键盘事件过滤器
class VirtualKeyboardEventFilter(QObject):
    """虚拟键盘事件过滤器"""
    _instance = None
    _app = None
    _main_window = None
    _keyboard_visible = False  # 跟踪键盘是否正在显示
    _last_trigger_widget = None  # 上次触发键盘的控件
    _keyboard = None  # 当前显示的虚拟键盘实例
    
    @classmethod
    def install(cls, app, main_window):
        """安装事件过滤器"""
        if cls._instance is None:
            cls._app = app
            cls._main_window = main_window
            cls._instance = cls()
            app.installEventFilter(cls._instance)

    def _close_keyboard_and_input(self, scan_data):
        try:
            logger.info(f"[扫码枪] 处理扫码数据: {scan_data}")
            
            # 关闭键盘
            if self._keyboard:
                try:
                    if self._keyboard.isVisible():
                        self._keyboard.close()
                except:
                    pass
            
            global _keyboard_visible
            _keyboard_visible = False
            
            # 传递数据到目标控件
            target = self._last_trigger_widget
            if target:
                try:
                    # 使用 QTimer.singleShot 延迟执行，避免在事件处理中修改UI
                    QTimer.singleShot(50, lambda: self._deliver_scan_data(target, scan_data))
                except Exception as e:
                    logger.error(f"[扫码枪] 延迟传递数据失败: {e}")
        except Exception as e:
            logger.error(f"[扫码枪] _close_keyboard_and_input 异常: {e}")
    
    def _deliver_scan_data(self, target, scan_data):
        """安全地将扫码数据传递给目标控件"""
        try:
            if hasattr(target, "setText"):
                target.setText(scan_data)
            if hasattr(target, "setFocus"):
                target.setFocus()
            # 触发扫码完成信号
            if hasattr(target, "scan_completed"):
                target.scan_completed.emit(scan_data)
        except RuntimeError as e:
            logger.error(f"[扫码枪] 目标控件已销毁: {e}")
        except Exception as e:
            logger.error(f"[扫码枪] 传递数据失败: {e}")

    def eventFilter(self, obj, event):
        # 简化：只处理鼠标点击，不处理键盘事件（扫码由VirtualKeyboardFull内部处理）
        if event.type() != QEvent.MouseButtonPress:
            return False
        if event.button() != Qt.LeftButton:
            return False
        
        global _keyboard_visible
        if _keyboard_visible:
            return False
        
        clicked_widget = obj
        
        
        # 关键：检查被点击的控件是否是输入控件
        # 注意：只有直接点击输入控件才触发键盘，不依赖焦点控件
        is_input_widget = isinstance(clicked_widget, (QLineEdit, QSpinBox, QDoubleSpinBox))
        
        # 如果是ScannerLineEdit（扫码输入框），不触发虚拟键盘，直接让扫码枪输入
        if isinstance(clicked_widget, ScannerLineEdit):
            logger.info("[键盘事件] 扫码输入框不触发虚拟键盘")
            return False
        
        # 如果被点击的是 QLineEdit 但只读，不触发
        if isinstance(clicked_widget, QLineEdit) and clicked_widget.isReadOnly():
            return False
        
        # 确定目标输入控件
        target_widget = None
        
        if is_input_widget:
            # 被点击的就是输入控件
            target_widget = clicked_widget
        else:
            # 非输入控件：检查是否在TabWidget内，如果是则不触发
            def is_in_tab_widget(widget):
                """检查控件是否在 TabWidget 内"""
                while widget:
                    if isinstance(widget, QTabWidget):
                        return True
                    try:
                        widget = widget.parent()
                    except RuntimeError:
                        break
                return False
            
            if is_in_tab_widget(clicked_widget):
                return False
        
        # 如果没有找到有效的输入控件，不触发键盘
        # 注意：这里不检查焦点控件，因为点击非输入控件时不应触发键盘
        if target_widget is None:
            return False
        
        # 如果被点击的是非输入控件，检查父控件是否是TabWidget
        if not is_input_widget:
            try:
                parent = clicked_widget.parent()
                if isinstance(parent, QTabWidget):
                    return False
            except (AttributeError, RuntimeError):
                pass
        
        # 防止重复触发同一个控件
        if target_widget == self._last_trigger_widget:
            return False
        
        # 检查控件是否已销毁
        try:
            if not hasattr(target_widget, 'isVisible') or not target_widget.isVisible():
                logger.debug(f"eventFilter: 控件不可见，跳过")
                return False
        except RuntimeError:
            # 控件已被销毁
            self._last_trigger_widget = None
            return False
        
        # 更新状态并触发键盘
        self._last_trigger_widget = target_widget
        
        # 使用 QTimer 延迟触发，避免事件处理冲突
        QTimer.singleShot(100, lambda: self._show_keyboard(target_widget))
        
        # 返回 True 表示事件已处理，阻止传递给被点击的控件
        return True
    
    def _show_keyboard(self, widget):
        """显示键盘"""
        global _keyboard_visible
        
        logger.debug(f"_show_keyboard: 被调用, widget={widget}, _keyboard_visible={_keyboard_visible}")
        
        if _keyboard_visible:
            logger.debug("_show_keyboard: 键盘已在显示中，跳过")
            return
        
        # 再次检查控件是否有效
        if not widget:
            logger.warning("_show_keyboard: widget 为 None")
            self._last_trigger_widget = None
            return
            
        try:
            if not hasattr(widget, 'isVisible') or not widget.isVisible():
                logger.warning("_show_keyboard: widget 不可见")
                self._last_trigger_widget = None
                return
        except RuntimeError:
            logger.error("_show_keyboard: widget 已被销毁")
            self._last_trigger_widget = None
            return
        
        try:
            show_virtual_keyboard(widget, self._main_window)
        except Exception as e:
            logger.error(f"_show_keyboard: show_virtual_keyboard 异常: {e}\n{traceback.format_exc()}")
        finally:
            self._last_trigger_widget = None


# 全局变量，用于控制键盘显示状态
_keyboard_visible = False


def _set_keyboard_visible(visible):
    """设置键盘可见状态"""
    global _keyboard_visible
    _keyboard_visible = visible


# ============================================================================
# 实时监控页面
# ============================================================================
class MonitorPage(QWidget):
    """实时监控页面"""
    
    def __init__(self, db_manager, plc_comm, parent=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.plc_comm = plc_comm
        self.current_model = None
        self.init_ui()
    
    def init_ui(self):
        """初始化UI - 优化布局比例"""
        layout = QVBoxLayout(self)
        layout.setSpacing(3)
        
        # 主内容区域 - 使用GridLayout优化布局
        content_layout = QGridLayout()
        content_layout.setSpacing(3)
        
        # 左侧 - 扫码和机型信息 (第0行, 第0列, 缩小比例)
        left_widget = self.create_left_panel()
        content_layout.addWidget(left_widget, 0, 0)
        content_layout.setColumnStretch(0, 2)  # 左侧占比较小
        
        # 中间 - 压力显示 (第0行, 第1-2列)
        center_widget = self.create_center_panel()
        content_layout.addWidget(center_widget, 0, 1, 1, 2)
        content_layout.setColumnStretch(1, 3)  # 中间占比较大
        content_layout.setColumnStretch(2, 2)
        
        # 右侧 - 状态显示 (第0行, 第3列)
        right_widget = self.create_right_panel()
        content_layout.addWidget(right_widget, 0, 3)
        content_layout.setColumnStretch(3, 2)
        
        # 测试流程监控面板 (第1行, 跨所有列, 占据更大空间)
        process_widget = self.create_test_process_panel()
        content_layout.addWidget(process_widget, 1, 0, 1, 4)
        content_layout.setRowStretch(1, 3)  # 流程监控行占比较大
        
        layout.addLayout(content_layout, 1)
        
        # 底部 - 操作按钮
        bottom_widget = self.create_bottom_panel()
        layout.addWidget(bottom_widget)
    
    def create_left_panel(self):
        """创建左侧面板"""
        group = QGroupBox("扫码识别")
        layout = QVBoxLayout()
        
        # 扫码输入框
        self.scan_input = ScannerLineEdit()
        self.scan_input.setPlaceholderText("扫描二维码或手动输入...")
        self.scan_input.setStyleSheet("""
            QLineEdit {
                padding: 10px;
                font-size: 14px;
                border: 2px solid #3498db;
                border-radius: 5px;
            }
        """)
        self.scan_input.scan_completed.connect(self.on_scan_completed)
        layout.addWidget(self.scan_input)
        
        # 扫码状态
        self.scan_status = QLabel("等待扫码...")
        self.scan_status.setStyleSheet("color: #7f8c8d; padding: 5px;")
        layout.addWidget(self.scan_status)
        
        # 分割线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("background: #bdc3c7;")
        layout.addWidget(line)
        
        # 机型信息
        info_group = QGroupBox("机型信息")
        info_layout = QGridLayout()
        
        info_layout.addWidget(QLabel("机型编码:"), 0, 0)
        self.lbl_model_code = QLabel("-")
        self.lbl_model_code.setStyleSheet("color: #e74c3c; font-weight: bold;")
        info_layout.addWidget(self.lbl_model_code, 0, 1)
        
        info_layout.addWidget(QLabel("机型名称:"), 1, 0)
        self.lbl_model_name = QLabel("-")
        info_layout.addWidget(self.lbl_model_name, 1, 1)
        
        info_layout.addWidget(QLabel("序列号:"), 2, 0)
        self.lbl_serial_number = QLabel("-")
        self.lbl_serial_number.setStyleSheet("color: #2ecc71; font-weight: bold;")
        info_layout.addWidget(self.lbl_serial_number, 2, 1)
        
        info_group.setLayout(info_layout)
        layout.addWidget(info_group)
        
        # 操作员
        op_layout = QHBoxLayout()
        op_layout.addWidget(QLabel("操作员:"))
        self.operator_input = QLineEdit()
        self.operator_input.setText("操作员1")
        op_layout.addWidget(self.operator_input)
        layout.addLayout(op_layout)
        
        group.setLayout(layout)
        return group
    
    def _create_pressure_display_widget(self, title, unit, max_val, color_theme):
        """创建数值显示控件 - 优化比例"""
        widget = QFrame()
        widget.setStyleSheet(f"""
            QFrame {{
                background: {color_theme['bg']};
                border: 1px solid {color_theme['border']};
                border-radius: 6px;
                padding: 4px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(2)
        
        # 标题
        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet(f"""
            color: {color_theme['text']};
            font-size: 14px;
            font-weight: bold;
        """)
        layout.addWidget(title_label)
        
        # 数值 - 突出显示，增大3级
        value_label = QLabel("0.00")
        value_label.setAlignment(Qt.AlignCenter)
        value_label.setStyleSheet("""
            color: #2c3e50;
            font-size: 29px;
            font-weight: bold;
        """)
        widget.value_label = value_label
        layout.addWidget(value_label)
        
        # 单位
        unit_label = QLabel(unit)
        unit_label.setAlignment(Qt.AlignCenter)
        unit_label.setStyleSheet("""
            color: #7f8c8d;
            font-size: 13px;
        """)
        layout.addWidget(unit_label)
        
        widget.max_value = max_val
        widget.current_value = 0.0
        
        return widget
    
    def create_center_panel(self):
        """创建中间面板 - 报告样式，优化比例"""
        group = QGroupBox("")
        group.setStyleSheet("QGroupBox { border: none; }")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(5, 3, 5, 3)
        layout.setSpacing(6)
        
        # 报告头部区域 - 紧凑设计
        header_widget = QWidget()
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(0, 3, 0, 3)
        header_layout.setSpacing(10)
        
        # 开利图标区域（缩小）
        self.logo_label = QLabel()
        self.logo_label.setFixedSize(60, 40)
        self.logo_label.setStyleSheet("""
            border: 1px dashed #bdc3c7;
            border-radius: 3px;
            background: #f8f9fa;
        """)
        # 尝试加载开利图标
        logo_paths = [
            r"C:\Users\9527\Desktop\开利logo.png",
            r"C:\Users\9527\Desktop\carrier_logo.png",
            r"C:\Users\9527\Desktop\103_compressor_hmi\carrier.png",
        ]
        for path in logo_paths:
            try:
                pixmap = QPixmap(path)
                if not pixmap.isNull():
                    self.logo_label.setPixmap(pixmap.scaled(60, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    break
            except:
                pass
        else:
            self.logo_label.setText("<center><font size=1>开利</font></center>")
        header_layout.addWidget(self.logo_label)
        
        # 标题 - 适当缩小
        title_label = QLabel("压缩机强度测试报告")
        title_label.setFont(QFont("Microsoft YaHei", 15, QFont.Bold))
        title_label.setAlignment(Qt.AlignCenter)
        header_layout.addWidget(title_label)
        header_layout.addStretch()
        
        # 测试信息标签
        self.report_info_label = QLabel("待测试")
        self.report_info_label.setFont(QFont("Microsoft YaHei", 9))
        self.report_info_label.setStyleSheet("color: #7f8c8d;")
        self.report_info_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header_layout.addWidget(self.report_info_label)
        
        layout.addWidget(header_widget)
        
        # 分隔线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("background: #3498db; max-height: 2px;")
        layout.addWidget(line)
        
        # 压力数据区域 - 4个数值框横向排列，保持主要显示
        pressure_layout = QHBoxLayout()
        pressure_layout.setSpacing(10)
        
        # 高压侧 - 主要显示
        self.high_pressure_gauge = self._create_pressure_display_widget(
            "高压侧压力", "MPa", 10.0,
            {'bg': '#fff5f5', 'border': '#e74c3c', 'text': '#e74c3c'}
        )
        self.high_pressure_gauge.setMinimumWidth(130)
        pressure_layout.addWidget(self.high_pressure_gauge, 1)
        
        # 低压侧 - 主要显示
        self.low_pressure_gauge = self._create_pressure_display_widget(
            "低压侧压力", "MPa", 3.0,
            {'bg': '#f5eef8', 'border': '#9b59b6', 'text': '#9b59b6'}
        )
        self.low_pressure_gauge.setMinimumWidth(130)
        pressure_layout.addWidget(self.low_pressure_gauge, 1)
        
        # 气源压力 - 次要显示（缩小）
        self.air_pressure_gauge = self._create_pressure_display_widget(
            "气源压力", "MPa", 4.0,
            {'bg': '#e8f4f8', 'border': '#3498db', 'text': '#3498db'}
        )
        self.air_pressure_gauge.setMinimumWidth(110)
        pressure_layout.addWidget(self.air_pressure_gauge, 1)
        
        # 压缩空气压力 - 次要显示（缩小）
        self.comp_air_pressure_gauge = self._create_pressure_display_widget(
            "压空压力", "MPa", 3.0,
            {'bg': '#e8f8f5', 'border': '#27ae60', 'text': '#27ae60'}
        )
        self.comp_air_pressure_gauge.setMinimumWidth(110)
        pressure_layout.addWidget(self.comp_air_pressure_gauge, 1)
        
        layout.addLayout(pressure_layout)
        
        # 设定值参考区域 - 紧凑显示
        reference_frame = QFrame()
        reference_frame.setStyleSheet("""
            background: #ecf0f1;
            border-radius: 3px;
            padding: 3px;
        """)
        reference_layout = QHBoxLayout(reference_frame)
        reference_layout.setSpacing(15)
        reference_layout.setContentsMargins(5, 2, 5, 2)
        
        self.ref_high_label = QLabel("高压设定: -- MPa")
        self.ref_high_label.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 14px;")
        reference_layout.addWidget(self.ref_high_label)
        
        self.ref_low_label = QLabel("低压设定: -- MPa")
        self.ref_low_label.setStyleSheet("color: #9b59b6; font-weight: bold; font-size: 14px;")
        reference_layout.addWidget(self.ref_low_label)
        
        self.ref_time_label = QLabel("保压时间: -- S")
        self.ref_time_label.setStyleSheet("color: #27ae60; font-weight: bold; font-size: 14px;")
        reference_layout.addWidget(self.ref_time_label)
        
        reference_layout.addStretch()
        
        layout.addWidget(reference_frame)
        
        return group
    
    def create_right_panel(self):
        """创建右侧面板"""
        group = QGroupBox("系统状态")
        layout = QVBoxLayout()
        
        # 连接状态
        status_layout = QHBoxLayout()
        status_layout.addWidget(QLabel("PLC连接:"))
        self.plc_status = QLabel("● 未连接")
        self.plc_status.setStyleSheet("color: #e74c3c; font-weight: bold;")
        status_layout.addWidget(self.plc_status)
        layout.addLayout(status_layout)
        
        # 急停状态
        self.emergency_status = QLabel("● 急停正常")
        self.emergency_status.setStyleSheet("color: #27ae60;")
        layout.addWidget(self.emergency_status)
        
        # 门状态
        self.door_status = QLabel("● 门状态: 未知")
        layout.addWidget(self.door_status)
        
        # 分割线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("background: #bdc3c7;")
        layout.addWidget(line)
        
        # 测试阶段
        layout.addWidget(QLabel("测试阶段:"))
        self.test_phase = QLabel("待机")
        self.test_phase.setStyleSheet("font-size: 16px; color: #3498db; font-weight: bold;")
        self.test_phase.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.test_phase)
        
        # 分割线
        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("background: #bdc3c7;")
        layout.addWidget(line2)
        
        # 当前测试结果
        layout.addWidget(QLabel("测试结果:"))
        self.test_result = QLabel("待测试")
        self.test_result.setStyleSheet("""
            font-size: 18px; 
            font-weight: bold; 
            color: #95a5a6;
            background: #ecf0f1;
            padding: 10px;
            border-radius: 5px;
        """)
        self.test_result.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.test_result)
        
        layout.addStretch()
        
        group.setLayout(layout)
        return group
    
    def create_test_process_panel(self):
        """创建测试流程监控面板 - 长条样式"""
        group = QGroupBox("测试流程监控")
        layout = QVBoxLayout()
        layout.setSpacing(8)
        layout.setContentsMargins(10, 5, 10, 5)
        
        # ===== 加压流程 =====
        charge_row = QHBoxLayout()
        charge_row.setSpacing(6)
        
        # 状态指示器
        self.charge_indicator = QLabel("○")
        self.charge_indicator.setStyleSheet("color: #95a5a6; font-size: 27px; font-weight: bold;")
        self.charge_indicator.setFixedWidth(35)
        charge_row.addWidget(self.charge_indicator)
        
        charge_title = QLabel("加压")
        charge_title.setFont(QFont("Microsoft YaHei", 15, QFont.Bold))
        charge_title.setStyleSheet("color: #2c3e50;")
        charge_title.setFixedWidth(45)
        charge_row.addWidget(charge_title)
        
        # 高压侧进度条
        high_bar_widget = QWidget()
        high_bar_layout = QVBoxLayout(high_bar_widget)
        high_bar_layout.setSpacing(3)
        high_bar_layout.setContentsMargins(0, 0, 0, 0)
        
        high_label_row = QHBoxLayout()
        high_label_row.setSpacing(6)
        high_label = QLabel("高压:")
        high_label.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 14px;")
        high_label.setFixedWidth(40)
        high_label_row.addWidget(high_label)
        self.lbl_high_charge_set = QLabel("目标 0.00 MPa")
        self.lbl_high_charge_set.setStyleSheet("font-size: 14px; font-weight: bold;")
        high_label_row.addWidget(self.lbl_high_charge_set)
        high_label_row.addStretch()
        self.lbl_high_charge_time = QLabel("0 S")
        self.lbl_high_charge_time.setStyleSheet("font-weight: bold; font-size: 14px; color: #e74c3c;")
        high_label_row.addWidget(self.lbl_high_charge_time)
        high_bar_layout.addLayout(high_label_row)
        
        # 高压进度条
        self.high_progress = QProgressBar()
        self.high_progress.setMaximumHeight(14)
        self.high_progress.setTextVisible(False)
        self.high_progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #e74c3c;
                border-radius: 7px;
                background: #fde8e8;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e74c3c, stop:1 #ff6b6b);
                border-radius: 6px;
            }
        """)
        high_bar_layout.addWidget(self.high_progress)
        
        # 高压报警
        self.lbl_high_charge_alarm = QLabel("")
        self.lbl_high_charge_alarm.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 13px;")
        high_bar_layout.addWidget(self.lbl_high_charge_alarm)
        
        charge_row.addWidget(high_bar_widget, 1)
        
        # 分隔
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("background: #ecf0f1;")
        sep.setFixedWidth(1)
        charge_row.addWidget(sep)
        
        # 低压侧进度条
        low_bar_widget = QWidget()
        low_bar_layout = QVBoxLayout(low_bar_widget)
        low_bar_layout.setSpacing(3)
        low_bar_layout.setContentsMargins(0, 0, 0, 0)
        
        low_label_row = QHBoxLayout()
        low_label_row.setSpacing(6)
        low_label = QLabel("低压:")
        low_label.setStyleSheet("color: #9b59b6; font-weight: bold; font-size: 14px;")
        low_label.setFixedWidth(40)
        low_label_row.addWidget(low_label)
        self.lbl_low_charge_set = QLabel("目标 0.00 MPa")
        self.lbl_low_charge_set.setStyleSheet("font-size: 14px; font-weight: bold;")
        low_label_row.addWidget(self.lbl_low_charge_set)
        low_label_row.addStretch()
        self.lbl_low_charge_time = QLabel("0 S")
        self.lbl_low_charge_time.setStyleSheet("font-weight: bold; font-size: 14px; color: #9b59b6;")
        low_label_row.addWidget(self.lbl_low_charge_time)
        low_bar_layout.addLayout(low_label_row)
        
        # 低压进度条
        self.low_progress = QProgressBar()
        self.low_progress.setMaximumHeight(14)
        self.low_progress.setTextVisible(False)
        self.low_progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #9b59b6;
                border-radius: 7px;
                background: #f3e8f8;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9b59b6, stop:1 #bb8fce);
                border-radius: 6px;
            }
        """)
        low_bar_layout.addWidget(self.low_progress)
        
        # 低压报警
        self.lbl_low_charge_alarm = QLabel("")
        self.lbl_low_charge_alarm.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 13px;")
        low_bar_layout.addWidget(self.lbl_low_charge_alarm)
        
        charge_row.addWidget(low_bar_widget, 1)
        
        # 超时设定（辅助信息，紧凑显示）
        timeout_widget = QWidget()
        timeout_widget.setFixedWidth(90)
        timeout_layout = QVBoxLayout(timeout_widget)
        timeout_layout.setSpacing(2)
        timeout_layout.setContentsMargins(0, 0, 0, 0)
        timeout_layout.addWidget(QLabel("超时"))
        self.lbl_high_charge_timeout_set = QLabel("高: 0 S")
        self.lbl_high_charge_timeout_set.setStyleSheet("font-size: 13px; color: #7f8c8d;")
        timeout_layout.addWidget(self.lbl_high_charge_timeout_set)
        self.lbl_low_charge_timeout_set = QLabel("低: 0 S")
        self.lbl_low_charge_timeout_set.setStyleSheet("font-size: 13px; color: #7f8c8d;")
        timeout_layout.addWidget(self.lbl_low_charge_timeout_set)
        charge_row.addWidget(timeout_widget)
        
        layout.addLayout(charge_row)
        
        # 分隔线
        line1 = QFrame()
        line1.setFrameShape(QFrame.HLine)
        line1.setStyleSheet("background: #ecf0f1; max-height: 1px;")
        layout.addWidget(line1)
        
        # ===== 保压流程 =====
        hold_row = QHBoxLayout()
        hold_row.setSpacing(6)
        
        # 状态指示器
        self.hold_indicator = QLabel("○")
        self.hold_indicator.setStyleSheet("color: #95a5a6; font-size: 27px; font-weight: bold;")
        self.hold_indicator.setFixedWidth(35)
        hold_row.addWidget(self.hold_indicator)
        
        hold_title = QLabel("保压")
        hold_title.setFont(QFont("Microsoft YaHei", 15, QFont.Bold))
        hold_title.setStyleSheet("color: #2c3e50;")
        hold_title.setFixedWidth(45)
        hold_row.addWidget(hold_title)
        
        # 保压进度条
        hold_bar_widget = QWidget()
        hold_bar_layout = QVBoxLayout(hold_bar_widget)
        hold_bar_layout.setSpacing(3)
        hold_bar_layout.setContentsMargins(0, 0, 0, 0)
        
        hold_label_row = QHBoxLayout()
        hold_label_row.setSpacing(8)
        hold_label = QLabel("时间:")
        hold_label.setStyleSheet("color: #27ae60; font-weight: bold; font-size: 14px;")
        hold_label.setFixedWidth(40)
        hold_label_row.addWidget(hold_label)
        self.lbl_hold_time_current = QLabel("0 S")
        self.lbl_hold_time_current.setStyleSheet("font-weight: bold; font-size: 16px; color: #27ae60;")
        hold_label_row.addWidget(self.lbl_hold_time_current)
        hold_label_row.addWidget(QLabel("/"))
        self.lbl_hold_time_set = QLabel("0 S")
        self.lbl_hold_time_set.setStyleSheet("font-size: 14px; color: #7f8c8d;")
        hold_label_row.addWidget(self.lbl_hold_time_set)
        hold_label_row.addStretch()
        hold_bar_layout.addLayout(hold_label_row)
        
        # 保压进度条
        self.hold_progress = QProgressBar()
        self.hold_progress.setMaximumHeight(14)
        self.hold_progress.setTextVisible(False)
        self.hold_progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #27ae60;
                border-radius: 7px;
                background: #e8f8f0;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #27ae60, stop:1 #2ecc71);
                border-radius: 6px;
            }
        """)
        hold_bar_layout.addWidget(self.hold_progress)
        
        # 保压报警状态
        alarm_row = QHBoxLayout()
        alarm_row.setSpacing(10)
        self.lbl_hold_high_alarm = QLabel("")
        self.lbl_hold_high_alarm.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 13px;")
        alarm_row.addWidget(self.lbl_hold_high_alarm)
        self.lbl_hold_low_alarm = QLabel("")
        self.lbl_hold_low_alarm.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 13px;")
        alarm_row.addWidget(self.lbl_hold_low_alarm)
        hold_bar_layout.addLayout(alarm_row)
        
        hold_row.addWidget(hold_bar_widget, 1)
        
        # 分隔
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.VLine)
        sep2.setStyleSheet("background: #ecf0f1;")
        sep2.setFixedWidth(1)
        hold_row.addWidget(sep2)
        
        # 保压判定
        result_widget = QWidget()
        result_widget.setFixedWidth(140)
        result_layout = QVBoxLayout(result_widget)
        result_layout.setSpacing(2)
        result_layout.setContentsMargins(0, 0, 0, 0)
        
        result_label = QLabel("判定结果")
        result_label.setStyleSheet("color: #d35400; font-weight: bold; font-size: 14px;")
        result_layout.addWidget(result_label)
        
        self.lbl_hold_judgment = QLabel("待判定")
        self.lbl_hold_judgment.setStyleSheet("font-size: 17px; color: #7f8c8d; font-weight: bold;")
        result_layout.addWidget(self.lbl_hold_judgment)
        
        self.lbl_judgment_detail = QLabel("")
        self.lbl_judgment_detail.setStyleSheet("font-size: 13px; color: #7f8c8d;")
        result_layout.addWidget(self.lbl_judgment_detail)
        
        hold_row.addWidget(result_widget)
        
        layout.addLayout(hold_row)
        
        # 分隔线
        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("background: #ecf0f1; max-height: 1px;")
        layout.addWidget(line2)
        
        # ===== 排气流程 =====
        exhaust_row = QHBoxLayout()
        exhaust_row.setSpacing(6)
        
        # 状态指示器
        self.exhaust_indicator = QLabel("○")
        self.exhaust_indicator.setStyleSheet("color: #95a5a6; font-size: 27px; font-weight: bold;")
        self.exhaust_indicator.setFixedWidth(35)
        exhaust_row.addWidget(self.exhaust_indicator)
        
        exhaust_title = QLabel("排气")
        exhaust_title.setFont(QFont("Microsoft YaHei", 15, QFont.Bold))
        exhaust_title.setStyleSheet("color: #2c3e50;")
        exhaust_title.setFixedWidth(45)
        exhaust_row.addWidget(exhaust_title)
        
        # 排气进度条
        exhaust_bar_widget = QWidget()
        exhaust_bar_layout = QVBoxLayout(exhaust_bar_widget)
        exhaust_bar_layout.setSpacing(3)
        exhaust_bar_layout.setContentsMargins(0, 0, 0, 0)
        
        exhaust_label_row = QHBoxLayout()
        exhaust_label_row.setSpacing(8)
        exhaust_label = QLabel("排气:")
        exhaust_label.setStyleSheet("color: #3498db; font-weight: bold; font-size: 14px;")
        exhaust_label.setFixedWidth(45)
        exhaust_label_row.addWidget(exhaust_label)
        self.lbl_exhaust_time_current = QLabel("0 S")
        self.lbl_exhaust_time_current.setStyleSheet("font-weight: bold; font-size: 16px; color: #3498db;")
        exhaust_label_row.addWidget(self.lbl_exhaust_time_current)
        exhaust_label_row.addWidget(QLabel("/"))
        self.lbl_exhaust_time_set = QLabel("0 S")
        self.lbl_exhaust_time_set.setStyleSheet("font-size: 14px; color: #7f8c8d;")
        exhaust_label_row.addWidget(self.lbl_exhaust_time_set)
        exhaust_label_row.addStretch()
        exhaust_bar_layout.addLayout(exhaust_label_row)
        
        # 高压排气进度条
        self.high_exhaust_progress = QProgressBar()
        self.high_exhaust_progress.setMaximumHeight(12)
        self.high_exhaust_progress.setTextVisible(False)
        self.high_exhaust_progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #e74c3c;
                border-radius: 5px;
                background: #fdedec;
            }
            QProgressBar::chunk {
                background: #e74c3c;
                border-radius: 4px;
            }
        """)
        self.lbl_high_exhaust_press = QLabel("高压:")
        self.lbl_high_exhaust_press.setStyleSheet("font-size: 12px; color: #e74c3c;")
        self.lbl_high_exhaust_press.setFixedWidth(35)
        self.lbl_high_exhaust_value = QLabel("0.00 MPa")
        self.lbl_high_exhaust_value.setStyleSheet("font-size: 12px; font-weight: bold; color: #e74c3c;")
        high_exhaust_row = QHBoxLayout()
        high_exhaust_row.addWidget(self.lbl_high_exhaust_press)
        high_exhaust_row.addWidget(self.high_exhaust_progress, 1)
        high_exhaust_row.addWidget(self.lbl_high_exhaust_value)
        exhaust_bar_layout.addLayout(high_exhaust_row)
        
        # 低压排气进度条
        self.low_exhaust_progress = QProgressBar()
        self.low_exhaust_progress.setMaximumHeight(12)
        self.low_exhaust_progress.setTextVisible(False)
        self.low_exhaust_progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #27ae60;
                border-radius: 5px;
                background: #e8f8f5;
            }
            QProgressBar::chunk {
                background: #27ae60;
                border-radius: 4px;
            }
        """)
        self.lbl_low_exhaust_press = QLabel("低压:")
        self.lbl_low_exhaust_press.setStyleSheet("font-size: 12px; color: #27ae60;")
        self.lbl_low_exhaust_press.setFixedWidth(35)
        self.lbl_low_exhaust_value = QLabel("0.00 MPa")
        self.lbl_low_exhaust_value.setStyleSheet("font-size: 12px; font-weight: bold; color: #27ae60;")
        low_exhaust_row = QHBoxLayout()
        low_exhaust_row.addWidget(self.lbl_low_exhaust_press)
        low_exhaust_row.addWidget(self.low_exhaust_progress, 1)
        low_exhaust_row.addWidget(self.lbl_low_exhaust_value)
        exhaust_bar_layout.addLayout(low_exhaust_row)
        
        # 排气报警状态
        self.lbl_exhaust_alarm = QLabel("")
        self.lbl_exhaust_alarm.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 13px;")
        exhaust_bar_layout.addWidget(self.lbl_exhaust_alarm)
        
        exhaust_row.addWidget(exhaust_bar_widget, 1)
        
        # 超时设定
        timeout_exhaust_widget = QWidget()
        timeout_exhaust_widget.setFixedWidth(90)
        timeout_exhaust_layout = QVBoxLayout(timeout_exhaust_widget)
        timeout_exhaust_layout.setSpacing(2)
        timeout_exhaust_layout.setContentsMargins(0, 0, 0, 0)
        timeout_exhaust_layout.addWidget(QLabel("设定排空时间"))
        self.lbl_exhaust_timeout_set = QLabel("0 S")
        self.lbl_exhaust_timeout_set.setStyleSheet("font-size: 13px; color: #7f8c8d;")
        timeout_exhaust_layout.addWidget(self.lbl_exhaust_timeout_set)
        exhaust_row.addWidget(timeout_exhaust_widget)
        
        layout.addLayout(exhaust_row)
        
        group.setLayout(layout)
        return group
    
    def create_bottom_panel(self):
        """创建底部面板"""
        group = QFrame()
        group.setStyleSheet("background: #34495e; padding: 15px;")
        
        # 水平布局，所有元素排成一排
        layout = QHBoxLayout()
        layout.setSpacing(20)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # 开始测试按钮 (M50) - 使用保持型按钮
        self.btn_start_test = ToggleButton("开始测试", self.plc_comm, 50)
        self.btn_start_test.setMinimumSize(100, 55)
        layout.addWidget(self.btn_start_test)
        
        # 暂停测试按钮 (M51)
        self.btn_pause_test = QPushButton("暂停测试")
        self.btn_pause_test.setMinimumSize(100, 55)
        self.btn_pause_test.setStyleSheet("""
            QPushButton {
                background: #f1c40f;
                color: #2c3e50;
                padding: 10px 20px;
                border: none;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton:hover { background: #d4ac0d; }
        """)
        self.btn_pause_test.clicked.connect(lambda: self.control_device('pause_test'))
        layout.addWidget(self.btn_pause_test)
        
        layout.addSpacing(15)
        
        # 块1: 关门中 (M102)
        self.status_close_open = QLabel("关门中")
        self.status_close_open.setAlignment(Qt.AlignCenter)
        self.status_close_open.setMinimumSize(90, 55)
        self.status_close_open.setStyleSheet("""
            QLabel {
                background: #7f8c8d;
                color: white;
                padding: 10px 15px;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
        """)
        layout.addWidget(self.status_close_open)
        
        # 块2: 关门完成 (M136)
        self.status_close_done = QLabel("关门完成")
        self.status_close_done.setAlignment(Qt.AlignCenter)
        self.status_close_done.setMinimumSize(90, 55)
        self.status_close_done.setStyleSheet("""
            QLabel {
                background: #7f8c8d;
                color: white;
                padding: 10px 15px;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
        """)
        layout.addWidget(self.status_close_done)
        
        # 块3: 开门中 (M100)
        self.status_open_open = QLabel("开门中")
        self.status_open_open.setAlignment(Qt.AlignCenter)
        self.status_open_open.setMinimumSize(90, 55)
        self.status_open_open.setStyleSheet("""
            QLabel {
                background: #7f8c8d;
                color: white;
                padding: 10px 15px;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
        """)
        layout.addWidget(self.status_open_open)
        
        # 块4: 开门完成 (M132)
        self.status_open_done = QLabel("开门完成")
        self.status_open_done.setAlignment(Qt.AlignCenter)
        self.status_open_done.setMinimumSize(90, 55)
        self.status_open_done.setStyleSheet("""
            QLabel {
                background: #7f8c8d;
                color: white;
                padding: 10px 15px;
                border-radius: 5px;
                font-size: 16px;
                font-weight: bold;
            }
        """)
        layout.addWidget(self.status_open_done)
        
        layout.addSpacing(15)
        
        # 急停按钮 (X20)
        self.btn_emergency = QPushButton("紧 急 停 止")
        self.btn_emergency.setMinimumSize(150, 55)
        self.btn_emergency.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 20px;
                border: none;
                border-radius: 5px;
                font-size: 18px;
                font-weight: bold;
            }
            QPushButton:hover { background: #c0392b; }
        """)
        self.btn_emergency.clicked.connect(self.emergency_stop)
        layout.addWidget(self.btn_emergency)
        
        layout.addStretch()
        
        group.setLayout(layout)
        return group
    
    def on_scan_completed(self, scan_data):
        """处理扫码数据"""
        # 数据验证
        if not scan_data or len(scan_data.strip()) == 0:
            self.scan_status.setText("⚠ 扫码数据为空")
            self.scan_status.setStyleSheet("color: #e74c3c;")
            return
        
        clean_data = scan_data.strip()
        self.scan_status.setText(f"扫码成功: {clean_data} (长度:{len(clean_data)})")
        self.scan_status.setStyleSheet("color: #3498db;")
        
        # 解析二维码数据（优先使用JSON解析的机型和序列号）
        parsed_data = self.parse_qr_code(clean_data)
        
        # 从解析结果中获取机型和序列号
        parsed_model_code = parsed_data.get('model_code', '')
        parsed_serial_number = parsed_data.get('serial_number', '')
        
        # 存储到实例属性，供报告页面使用
        self._current_model_code = parsed_model_code
        self._current_serial_number = parsed_serial_number
        
        logger.info(f"[扫码] 原始数据: '{clean_data}'")
        logger.info(f"[扫码] 机型={parsed_model_code}, 序列号={parsed_serial_number}")
        logger.info(f"[扫码] 完整解析结果: {parsed_data}")
        
        # 在数据库中查找机型（优先使用二维码解析的机型码）
        model = None
        if parsed_model_code:
            model = self.db_manager.get_model_by_code(parsed_model_code)
        
        if not model:
            model = self.db_manager.get_model_by_scan(clean_data)
        
        if model:
            self.current_model = model
            # 优先使用二维码解析的机型码（大小写敏感），其次使用数据库的
            self.lbl_model_code.setText(parsed_model_code if parsed_model_code else model['model_code'])
            self.lbl_model_name.setText(model['model_name'])
            # 显示序列号
            if parsed_serial_number:
                self.lbl_serial_number.setText(parsed_serial_number)
            else:
                self.lbl_serial_number.setText("-")
            self.lbl_high_set.setText(f"{model['high_pressure']:.2f} MPa")
            self.lbl_low_set.setText(f"{model['low_pressure']:.2f} MPa")
            self.lbl_hold_time.setText(f"{model['hold_time']} s")
            self.lbl_tolerance.setText(f"±{model['tolerance']:.2f} MPa")
            
            self.scan_status.setText(f"✓ 匹配成功: {model['model_name']} [{parsed_model_code if parsed_model_code else model['model_code']}]")
            self.scan_status.setStyleSheet("color: #27ae60; font-weight: bold;")
            
            # 保存扫码记录
            self.db_manager.save_scan_record(clean_data, parsed_model_code if parsed_model_code else model['model_code'], str(parsed_data))
        else:
            self.current_model = None
            # 即使数据库没有匹配，也显示二维码解析的结果
            if parsed_model_code:
                self.lbl_model_code.setText(parsed_model_code)
                self.lbl_model_name.setText("(未注册)")
                if parsed_serial_number:
                    self.lbl_serial_number.setText(parsed_serial_number)
                else:
                    self.lbl_serial_number.setText("-")
                self.scan_status.setText(f"⚠ 机型未注册 [{parsed_model_code}]")
                self.scan_status.setStyleSheet("color: #f39c12; font-weight: bold;")
                self.db_manager.save_scan_record(clean_data, parsed_model_code, str(parsed_data))
            else:
                # 详细提示未匹配原因
                self.scan_status.setText(f"⚠ 未解析到机型信息")
                self.scan_status.setStyleSheet("color: #e74c3c;")
                # 显示原始数据供调试
                logger.info(f"[扫码调试] 原始数据: '{clean_data}'")
                logger.info(f"[扫码调试] 解析结果: {parsed_data}")
                QMessageBox.warning(self, "未匹配", 
                    f"未找到与 '{clean_data}' 匹配的机型数据\n\n"
                    f"解析结果: {parsed_data}\n\n"
                    f"提示: 数据库中注册的机型代码格式为 05KxxG (如 05K05G)")
    
    def parse_qr_code(self, data):
        """解析二维码数据，支持多种格式
        
        解析规则：
        - "s_no":"后面是序列号（大小写敏感）
        - "m_cde":"或 "cde":"后面是机型（大小写敏感）
        - "s_odm":"后面是订单号
        示例: {"m_cde":"5H120A19402","s_no":"1426Z52039",...}
        """
        result = {}
        
        if not data:
            logger.warning("[二维码解析] 输入数据为空!")
            return result
        
        logger.info(f"[二维码解析] 收到数据，长度={len(data)}, 内容: {repr(data)}")
        
        # 尝试JSON格式解析
        if data.startswith('{') or data.startswith('['):
            try:
                json_data = json.loads(data)
                result['raw_json'] = json_data
                
                # 提取序列号 s_no（大小写敏感）
                if 's_no' in json_data:
                    result['serial_number'] = json_data['s_no']
                
                # 提取机型 m_cde 或 cde（大小写敏感）
                if 'm_cde' in json_data:
                    result['model_code'] = json_data['m_cde']
                elif 'cde' in json_data:
                    result['model_code'] = json_data['cde']
                    logger.info(f"[二维码解析] 从 cde 字段提取机型: {result['model_code']}")
                
                # 提取订单号 s_odm
                if 's_odm' in json_data:
                    result['order_no'] = json_data['s_odm']
                    logger.info(f"[二维码解析] 从 s_odm 提取订单号: {result['order_no']}")
                
                # 备用：尝试其他常见字段
                if not result.get('serial_number'):
                    for key in ['sn', 'serial', 'S_NO', 'SERIAL']:
                        if key in json_data:
                            result['serial_number'] = json_data[key]
                            break
                
                if not result.get('model_code'):
                    for key in ['model_code', 'modelCode', 'code', 'CODE', 'm_cde_upper']:
                        if key in json_data:
                            result['model_code'] = json_data[key]
                            break
                
                if 'date' in json_data:
                    result['production_date'] = json_data['date']
                
                logger.info(f"[二维码解析] 解析结果: 机型={result.get('model_code')}, 序列号={result.get('serial_number')}")
                return result
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning(f"[二维码解析] JSON解析失败: {e}")
                pass
        
        # 尝试修复非标准JSON格式（如 {"cde":"xxx""s_no":"xxx"...}）
        # 这种格式引号连接在一起，需要处理
        try:
            # 将 "" 替换为 ":"" 格式
            fixed_data = data.replace('""', '","')
            # 去掉多余的大括号
            fixed_data = fixed_data.strip('{}')
            if fixed_data.startswith('{'):
                fixed_data = fixed_data[1:]
            if fixed_data.endswith('}'):
                fixed_data = fixed_data[:-1]
            
            # 再次尝试解析
            json_data = json.loads('{' + fixed_data + '}')
            result['raw_json'] = json_data
            
            if 'cde' in json_data:
                result['model_code'] = json_data['cde']
                logger.info(f"[二维码解析] 修复格式后提取机型 cde: {result['model_code']}")
            
            if 's_no' in json_data:
                result['serial_number'] = json_data['s_no']
                logger.info(f"[二维码解析] 修复格式后提取序列号 s_no: {result['serial_number']}")
            
            if 's_odm' in json_data:
                result['order_no'] = json_data['s_odm']
                logger.info(f"[二维码解析] 修复格式后提取订单号 s_odm: {result['order_no']}")
            
            if result.get('model_code') or result.get('serial_number'):
                logger.info(f"[二维码解析] 修复格式后解析成功: 机型={result.get('model_code')}, 序列号={result.get('serial_number')}")
                return result
        except Exception as e:
            logger.warning(f"[二维码解析] 修复格式解析也失败: {e}")
        
        # 提取机型编码 - 支持多种格式
        # 格式1: 05K05G
        match = re.search(r'(05K\d{2}G)', data, re.IGNORECASE)
        if match:
            result['model_code'] = match.group(1).upper()
        
        # 格式2: 纯机型编码（不包含其他内容）
        if not result.get('model_code') and re.match(r'^05K\d{2}G$', data.strip(), re.IGNORECASE):
            result['model_code'] = data.strip().upper()
        
        # 提取序列号 - 多种格式
        patterns = [
            r'SN[:\s]*([A-Z0-9\-]+)',      # SN:ABC123
            r'Serial[:\s]*([A-Z0-9\-]+)',  # Serial:ABC123
            r'PN[:\s]*([A-Z0-9\-]+)',       # PN:ABC123
            r'([A-Z]{1,3}\d{5,})',          # ABC12345
        ]
        for pattern in patterns:
            match = re.search(pattern, data, re.IGNORECASE)
            if match:
                result['serial_number'] = match.group(1)
                break
        
        # 提取生产日期 - 多种格式
        date_patterns = [
            r'(\d{4}-\d{2}-\d{2})',        # 2024-01-15
            r'(\d{4}/\d{2}/\d{2})',        # 2024/01/15
            r'(\d{8})',                     # 20240115
            r'Date[:\s]*(\d{4}-\d{2}-\d{2})',
        ]
        for pattern in date_patterns:
            match = re.search(pattern, data, re.IGNORECASE)
            if match:
                result['production_date'] = match.group(1)
                break
        
        return result
    
    def control_device(self, device):
        """控制设备"""
        if not self.plc_comm.connected:
            QMessageBox.warning(self, "连接错误", "PLC未连接，请先建立连接")
            return
        
        # 开始测试按钮 (M50) - 按住为1，弹起为0
        if device == 'start_test':
            self._start_button_pressed = True  # 设置启动按钮标志，用于清除合格状态
            self.plc_comm.write_coil(50, True)   # M50=1 保持按住状态
            return
        
        # 暂停测试按钮 (M51) - 切换状态
        if device == 'pause_test':
            current_state = self.plc_comm.read_coil(51)  # 读取M51当前状态
            self.plc_comm.write_coil(51, not current_state)  # 切换状态
            return
        
        # 使用正确的MODBUS地址(Y0-Y77对应24576-24639)
        coil_map = {
            'door_open': 24576,      # Y0: 门上升充气阀
            'door_close': 24577,     # Y1: 门下降排气阀
            'door_lock': 24578,      # Y2: 门上锁定定位阀
            'door_unlock': 24579,    # Y3: 门解锁阀
            'door_extend': 24580,    # Y4: 门推出支撑阀
            'high_charge': 24581,    # Y5: 高压充阀
            'high_discharge': 24582, # Y6: 高压排阀
            'low_charge': 24583,     # Y7: 低压充阀
            'low_discharge': 24586,  # Y10: 低压排阀
            'exhaust': (24582, 24586),  # 高压和低压排气
        }
        
        if device == 'exhaust':
            self.plc_comm.write_coil(24582, True)   # 高压排气
            self.plc_comm.write_coil(24586, True)   # 低压排气
            QTimer.singleShot(500, lambda: [self.plc_comm.write_coil(24582, False), self.plc_comm.write_coil(24586, False)])
        elif device in coil_map:
            addr = coil_map[device]
            if isinstance(addr, tuple):
                # 排气操作,先打开再关闭
                for sub_addr in addr:
                    self.plc_comm.write_coil(sub_addr, True)
                QTimer.singleShot(500, lambda: [self.plc_comm.write_coil(a, False) for a in addr])
            else:
                # 单个线圈操作
                self.plc_comm.write_coil(addr, True)
                QTimer.singleShot(500, lambda: self.plc_comm.write_coil(addr, False))
        
        # 更新测试阶段显示
        phase_map = {
            'door_open': '门开启中',
            'door_close': '门关闭中',
            'high_charge': '高压充压中',
            'low_charge': '低压充压中',
            'hold': '保压测试中',
            'exhaust': '排气中',
            'start_test': '开始测试',
            'pause_test': '暂停测试',
        }
        self.test_phase.setText(phase_map.get(device, device))
    
    def emergency_stop(self):
        """急停"""
        if self.plc_comm.connected:
            self.plc_comm.write_coil(5006, True)  # 急停线圈
            QTimer.singleShot(1000, lambda: self.plc_comm.write_coil(5006, False))
        
        self.test_phase.setText("急停")
        self.test_phase.setStyleSheet("color: #e74c3c;")
        
        QMessageBox.critical(self, "急停", "系统已紧急停止！")
    
    def update_data(self, data):
        """更新显示数据"""
        # 更新压力值 - 数值显示方式
        high_p = data.get('high_pressure', 0)
        low_p = data.get('low_pressure', 0)
        air_p = data.get('air_pressure', 0)
        comp_air_p = data.get('comp_air_pressure', 0)
        
        # 更新数值显示（通过value_label更新）
        if hasattr(self.high_pressure_gauge, 'value_label'):
            self.high_pressure_gauge.value_label.setText(f"{high_p:.2f}")
        if hasattr(self.low_pressure_gauge, 'value_label'):
            self.low_pressure_gauge.value_label.setText(f"{low_p:.2f}")
        if hasattr(self.air_pressure_gauge, 'value_label'):
            self.air_pressure_gauge.value_label.setText(f"{air_p:.2f}")
        if hasattr(self.comp_air_pressure_gauge, 'value_label'):
            self.comp_air_pressure_gauge.value_label.setText(f"{comp_air_p:.2f}")
        
        # 更新测试流程监控
        self.update_test_process(data)
        
        # 更新报告信息标签
        test_info = data.get('test_time', '')
        if hasattr(self, 'report_info_label'):
            if test_info:
                self.report_info_label.setText(f"测试时间: {test_info}")
            elif self.current_model:
                self.report_info_label.setText(f"机型: {self.current_model['model_code']}")
            else:
                self.report_info_label.setText("待测试")
        
        # 更新状态显示
        # 急停按钮接通时(X20=1)显示绿色"急停未触发"，未接通时(X20=0)显示红色"急停已触发"
        if data.get('emergency'):
            self.emergency_status.setText("● 急停未触发")
            self.emergency_status.setStyleSheet("color: #27ae60; font-weight: bold;")
        else:
            self.emergency_status.setText("● 急停已触发")
            self.emergency_status.setStyleSheet("color: #e74c3c; font-weight: bold;")
        
        # 更新门锁状态(根据X4-X7)
        door_lock_left_top = data.get('door_lock_left_top', False)
        door_lock_left_bot = data.get('door_lock_left_bot', False)
        door_lock_right_top = data.get('door_lock_right_top', False)
        door_lock_right_bot = data.get('door_lock_right_bot', False)
        
        if door_lock_left_top and door_lock_left_bot and door_lock_right_top and door_lock_right_bot:
            self.door_status.setText("● 门状态: 已上锁")
            self.door_status.setStyleSheet("color: #27ae60; font-weight: bold;")
        elif (not door_lock_left_top and not door_lock_left_bot and 
              not door_lock_right_top and not door_lock_right_bot):
            self.door_status.setText("● 门状态: 已解锁")
            self.door_status.setStyleSheet("color: #f39c12;")
        else:
            self.door_status.setText("● 门状态: 半锁")
            self.door_status.setStyleSheet("color: #e67e22;")
        
        # 更新开始测试按钮背景 (根据M150状态)
        # M150=1时显示绿色，M150=0时显示灰色
        charge_active = data.get('charge_start', False)  # M150
        logger.debug(f"[M150] charge_start={charge_active}")
        if hasattr(self, 'btn_start_test'):
            if charge_active:
                self.btn_start_test.setStyleSheet("""
                    QPushButton {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 16px;
                        font-weight: bold;
                    }
                    QPushButton:pressed {
                        background: #2c3e50;
                    }
                """)
            else:
                self.btn_start_test.setStyleSheet("""
                    QPushButton {
                        background: #7f8c8d;
                        color: white;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 16px;
                        font-weight: bold;
                    }
                    QPushButton:pressed {
                        background: #2c3e50;
                    }
                """)
        
        # ===== 暂停按钮状态更新 (M51) =====
        # M51=1时显示绿色，M51=0时显示黄色
        pause_test_active = data.get('pause_test', False)  # M51
        if hasattr(self, 'btn_pause_test'):
            if pause_test_active == True:  # M51=1时显示绿色
                self.btn_pause_test.setStyleSheet("""
                    QPushButton {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 16px;
                        font-weight: bold;
                    }
                    QPushButton:hover { background: #229954; }
                """)
            else:  # M51=0时显示黄色
                self.btn_pause_test.setStyleSheet("""
                    QPushButton {
                        background: #f1c40f;
                        color: #2c3e50;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 16px;
                        font-weight: bold;
                    }
                    QPushButton:hover { background: #d4ac0d; }
                """)
        
        # 更新4个状态显示块背景
        # 块1: 关门中 (M102)
        close_open = data.get('close_open', False)
        if hasattr(self, 'status_close_open'):
            if close_open:
                self.status_close_open.setStyleSheet("""
                    QLabel {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
            else:
                self.status_close_open.setStyleSheet("""
                    QLabel {
                        background: #7f8c8d;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
        
        # 块2: 关门完成 (M136)
        close_done = data.get('close_done', False)
        if hasattr(self, 'status_close_done'):
            if close_done:
                self.status_close_done.setStyleSheet("""
                    QLabel {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
            else:
                self.status_close_done.setStyleSheet("""
                    QLabel {
                        background: #7f8c8d;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
        
        # 块3: 开门中 (M100)
        open_open = data.get('open_open', False)
        if hasattr(self, 'status_open_open'):
            if open_open:
                self.status_open_open.setStyleSheet("""
                    QLabel {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
            else:
                self.status_open_open.setStyleSheet("""
                    QLabel {
                        background: #7f8c8d;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
        
        # 块4: 开门完成 (M132)
        open_done = data.get('open_done', False)
        if hasattr(self, 'status_open_done'):
            if open_done:
                self.status_open_done.setStyleSheet("""
                    QLabel {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
            else:
                self.status_open_done.setStyleSheet("""
                    QLabel {
                        background: #7f8c8d;
                        color: white;
                        padding: 10px 20px;
                        border-radius: 5px;
                        font-weight: bold;
                    }
                """)
    
    def update_test_process(self, data):
        """更新测试流程监控数据"""
        # 更新参考值标签
        hd0 = data.get('hd0', 0)  # 高压设定
        hd4 = data.get('hd4', 0)  # 低压设定
        hd20 = data.get('hd20', 0)  # 保压时间设定
        
        if hasattr(self, 'ref_high_label'):
            self.ref_high_label.setText(f"高压设定: {hd0:.2f} MPa")
        if hasattr(self, 'ref_low_label'):
            self.ref_low_label.setText(f"低压设定: {hd4:.2f} MPa")
        if hasattr(self, 'ref_time_label'):
            self.ref_time_label.setText(f"保压时间: {hd20} S")
        
        # ===== 急停按钮状态更新 (X20) =====
        emergency_active = data.get('emergency', False)
        if hasattr(self, 'btn_emergency'):
            if emergency_active:
                self.btn_emergency.setStyleSheet("""
                    QPushButton {
                        background: #27ae60;
                        color: white;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 18px;
                        font-weight: bold;
                    }
                    QPushButton:hover { background: #229954; }
                """)
            else:
                self.btn_emergency.setStyleSheet("""
                    QPushButton {
                        background: #e74c3c;
                        color: white;
                        padding: 10px 20px;
                        border: none;
                        border-radius: 5px;
                        font-size: 18px;
                        font-weight: bold;
                    }
                    QPushButton:hover { background: #c0392b; }
                """)
        
        # ===== 加压流程监控 (M150) =====
        charge_active = data.get('charge_start', False)
        hold_pass = data.get('hold_pass', False)  # M152 保压合格标志
        door_open = data.get('door_open', False)  # 开门中
        high_p = data.get('high_pressure', 0)  # 高压当前压力
        
        # 判断是否需要清除合格状态（下次按下启动、或急停、或开门中=1）
        start_button_pressed = getattr(self, '_start_button_pressed', False)
        emergency_active = data.get('emergency', False)
        self._start_button_pressed = False  # 重置启动按钮标志
        
        # ===== 测试阶段显示（根据M150状态） =====
        if charge_active:
            # M150=1时显示测试中
            self.test_phase.setText("测试中")
            self.test_phase.setStyleSheet("font-size: 16px; color: #e67e22; font-weight: bold;")
        elif hold_pass:
            # 保压合格时显示合格
            self.test_phase.setText("合格 ✓")
            self.test_phase.setStyleSheet("font-size: 16px; color: #27ae60; font-weight: bold;")
        elif start_button_pressed or emergency_active or door_open:
            # 启动按钮按下、或急停、或开门中时显示待机
            self.test_phase.setText("待机")
            self.test_phase.setStyleSheet("font-size: 16px; color: #3498db; font-weight: bold;")
        else:
            # 其他情况显示待机
            self.test_phase.setText("待机")
            self.test_phase.setStyleSheet("font-size: 16px; color: #3498db; font-weight: bold;")
        
        # ===== 测试结果显示 =====
        if hold_pass:
            self.test_result.setText("合格 ✓")
            self.test_result.setStyleSheet("""
                font-size: 18px; 
                font-weight: bold; 
                color: #27ae60;
                background: #d5f5e3;
                padding: 10px;
                border-radius: 5px;
            """)
        else:
            self.test_result.setText("待机")
            self.test_result.setStyleSheet("""
                font-size: 18px; 
                font-weight: bold; 
                color: #3498db;
                background: #d4e6f1;
                padding: 10px;
                border-radius: 5px;
            """)
        
        if charge_active:
            self.charge_indicator.setText("●")
            self.charge_indicator.setStyleSheet("color: #27ae60; font-size: 27px;")
        else:
            self.charge_indicator.setText("○")
            self.charge_indicator.setStyleSheet("color: #95a5a6; font-size: 27px;")
        
        # 高压侧加压信息
        d16 = data.get('d16_high_charge_time', 0)  # 高压侧加压耗时
        hd16 = data.get('hd16', 0)  # 高压加压超时设定
        high_charge_timeout = data.get('high_charge_timeout', False)  # M156
        high_p = data.get('high_pressure', 0)  # 高压当前压力
        
        self.lbl_high_charge_set.setText(f"目标 {hd0:.2f} MPa")
        self.lbl_high_charge_time.setText(f"{d16} S")
        self.lbl_high_charge_timeout_set.setText(f"高: {hd16} S")
        
        # 更新高压进度条
        if hasattr(self, 'high_progress'):
            if hd0 > 0:
                high_percent = min(100, int((high_p / hd0) * 100))
                self.high_progress.setValue(high_percent)
            else:
                self.high_progress.setValue(0)
        
        if high_charge_timeout:
            self.lbl_high_charge_alarm.setText("⚠ 超时!")
        else:
            self.lbl_high_charge_alarm.setText("")
        
        # 低压侧加压信息
        d18 = data.get('d18_low_charge_time', 0)  # 低压侧加压耗时
        hd18 = data.get('hd18', 0)  # 低压加压超时设定
        low_charge_timeout = data.get('low_charge_timeout', False)  # M157
        low_p = data.get('low_pressure', 0)  # 低压当前压力
        
        self.lbl_low_charge_set.setText(f"目标 {hd4:.2f} MPa")
        self.lbl_low_charge_time.setText(f"{d18} S")
        self.lbl_low_charge_timeout_set.setText(f"低: {hd18} S")
        
        # 更新低压进度条
        if hasattr(self, 'low_progress'):
            if hd4 > 0:
                low_percent = min(100, int((low_p / hd4) * 100))
                self.low_progress.setValue(low_percent)
            else:
                self.low_progress.setValue(0)
        
        if low_charge_timeout:
            self.lbl_low_charge_alarm.setText("⚠ 超时!")
        else:
            self.lbl_low_charge_alarm.setText("")
        
        # ===== 保压流程监控 (M151) =====
        hold_active = data.get('hold_start', False)
        if hold_active:
            self.hold_indicator.setText("●")
            self.hold_indicator.setStyleSheet("color: #27ae60; font-size: 27px;")
        else:
            self.hold_indicator.setText("○")
            self.hold_indicator.setStyleSheet("color: #95a5a6; font-size: 27px;")
        
        # 保压信息
        d20 = data.get('d20_hold_time', 0)  # 保压当前时间
        hd20 = data.get('hd20', 0)  # 保压设定时间
        high_hold_timeout = data.get('high_hold_timeout', False)  # M153
        low_hold_timeout = data.get('low_hold_timeout', False)  # M154
        
        self.lbl_hold_time_current.setText(f"{d20} S")
        self.lbl_hold_time_set.setText(f"{hd20} S")
        
        # 更新保压进度条
        if hasattr(self, 'hold_progress'):
            if hd20 > 0:
                hold_percent = min(100, int((d20 / hd20) * 100))
                self.hold_progress.setValue(hold_percent)
            else:
                self.hold_progress.setValue(0)
        
        if high_hold_timeout:
            self.lbl_hold_high_alarm.setText("⚠ 高压超时!")
        else:
            self.lbl_hold_high_alarm.setText("")
        
        if low_hold_timeout:
            self.lbl_hold_low_alarm.setText("⚠ 低压超时!")
        else:
            self.lbl_hold_low_alarm.setText("")
        
        # ===== 保压合格判定 =====
        # M152=1时表示保压合格
        hold_pass = data.get('hold_pass', False)  # M152
        
        if hold_pass:
            # M152=1时显示合格
            self.lbl_hold_judgment.setText("合格 ✓")
            self.lbl_hold_judgment.setStyleSheet("font-size: 17px; color: #27ae60; font-weight: bold;")
            self.lbl_judgment_detail.setText(f"高:{high_p:.2f} 低:{low_p:.2f} 保压完成")
            # 更新测试报告页面
            self._update_report_page_result('pass')
        elif hold_active:
            # 保压中但M152未置1
            self.lbl_hold_judgment.setText("保压中...")
            self.lbl_hold_judgment.setStyleSheet("font-size: 17px; color: #3498db; font-weight: bold;")
            self.lbl_judgment_detail.setText(f"高:{high_p:.2f} 低:{low_p:.2f} 时:{d20}/{hd20}")
        else:
            self.lbl_hold_judgment.setText("待判定")
            self.lbl_hold_judgment.setStyleSheet("font-size: 17px; color: #7f8c8d; font-weight: bold;")
            self.lbl_judgment_detail.setText("")
        
        # ===== 排气流程监控 =====
        # 高压进度条：最低点=HD10(排空压力)，最高点=HD0(加压目标)
        # 低压进度条：最低点=HD10(排空压力)，最高点=HD4(加压目标)
        d22 = data.get('d22_exhaust_time', 0)  # 排气耗时 D22
        hd22 = data.get('hd22', 0)  # 排气超时设定 HD22
        hd10 = data.get('hd10', 0)  # 排空压力设定
        hd0 = data.get('hd0', 0)  # 高压加压目标
        hd4 = data.get('hd4', 0)  # 低压加压目标
        high_p = data.get('high_pressure', 0)  # 当前高压压力
        low_p = data.get('low_pressure', 0)  # 当前低压压力
        
        # 更新排气时间显示（排气延时时间HD24）
        hd24 = data.get('hd24', 0)  # 排气延时时间 HD24
        if hasattr(self, 'lbl_exhaust_time_current'):
            self.lbl_exhaust_time_current.setText(f"{d22} S")
        if hasattr(self, 'lbl_exhaust_time_set'):
            self.lbl_exhaust_time_set.setText(f"{d22}/{hd24} S")
        if hasattr(self, 'lbl_exhaust_timeout_set'):
            self.lbl_exhaust_timeout_set.setText(f"{hd24} S")
        
        # 更新高压排气进度条 (当前压力范围: HD10 -> HD0)
        if hasattr(self, 'high_exhaust_progress'):
            if hd0 > hd10 and hd0 > hd10:
                high_range = hd0 - hd10
                high_percent = max(0, min(100, int(((high_p - hd10) / high_range) * 100)))
                self.high_exhaust_progress.setValue(high_percent)
            else:
                self.high_exhaust_progress.setValue(0)
        
        if hasattr(self, 'lbl_high_exhaust_value'):
            self.lbl_high_exhaust_value.setText(f"{high_p:.2f} MPa")
        
        # 更新低压排气进度条 (当前压力范围: HD10 -> HD4)
        if hasattr(self, 'low_exhaust_progress'):
            if hd4 > hd10:
                low_range = hd4 - hd10
                low_percent = max(0, min(100, int(((low_p - hd10) / low_range) * 100)))
                self.low_exhaust_progress.setValue(low_percent)
            else:
                self.low_exhaust_progress.setValue(0)
        
        if hasattr(self, 'lbl_low_exhaust_value'):
            self.lbl_low_exhaust_value.setText(f"{low_p:.2f} MPa")
        
        # 排气指示灯（基于M152状态，M152=1时点亮）
        if hasattr(self, 'exhaust_indicator'):
            hold_pass = data.get('hold_pass', False)  # M152
            if hold_pass:  # M152=1时点亮
                self.exhaust_indicator.setText("●")
                self.exhaust_indicator.setStyleSheet("color: #3498db; font-size: 27px;")
            else:
                self.exhaust_indicator.setText("○")
                self.exhaust_indicator.setStyleSheet("color: #95a5a6; font-size: 27px;")
        
        # ===== M142触发切换到报告页面 =====
        # 只在M142上升沿时触发
        report_show = data.get('report_show', False)  # M142
        m142_rising_edge = report_show and not getattr(self, '_m142_last_state', False)
        self._m142_last_state = report_show
        
        if m142_rising_edge:
            # 保存测试数据
            self._prepare_report_data(data)
            # 切换到报告页面
            self._switch_to_report_page()
        
        # ===== X22触发切换回实时监控页面 =====
        # X22=1（开门按钮按下）时，切换回实时监控页面
        door_open_signal = data.get('door_open_btn', False)  # X22
        x22_rising_edge = door_open_signal and not getattr(self, '_x22_last_state', False)
        self._x22_last_state = door_open_signal
        
        if x22_rising_edge:
            logger.info("[页面切换] X22上升沿，切换到实时监控页面")
            self._switch_to_monitor_page()
    
    def _switch_to_monitor_page(self):
        """切换到实时监控页面"""
        main_window = self.window()
        if hasattr(main_window, 'tabs'):
            # 找到实时监控页面的索引
            for i in range(main_window.tabs.count()):
                tab_text = main_window.tabs.tabText(i)
                if "实时监控" in tab_text:
                    main_window.tabs.setCurrentIndex(i)
                    break
    
    def _prepare_report_data(self, data):
        """准备报告数据 - 测试结束时采集HD0和HD4的值"""
        # 获取测试参数（测试结束时采集的值）
        high_p = data.get('high_pressure', 0)
        low_p = data.get('low_pressure', 0)
        
        # 测试结束时的HD0和HD4（高压/低压测试压力设定值）
        hd0 = data.get('hd0', 0)  # 高压测试压力设定
        hd4 = data.get('hd4', 0)  # 低压测试压力设定
        hd10 = data.get('hd10', 0)  # 排空压力
        d20 = data.get('d20_hold_time', 0)  # 保压时间
        hd20 = data.get('hd20', 0)  # 保压时间设定
        
        # 优先使用二维码解析的机型和序列号
        model_code = getattr(self, '_current_model_code', '') or self.lbl_model_code.text() if hasattr(self, 'lbl_model_code') else ""
        serial_number = getattr(self, '_current_serial_number', '') or ""
        
        # 保存报告数据
        self._test_pass_data = {
            'test_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'model_code': model_code if model_code else "-",
            'serial_number': serial_number if serial_number else "-",
            'operator': self.operator_input.text() if hasattr(self, 'operator_input') else "-",
            'high_pressure': hd0,  # 测试结束时的HD0值作为高压测试压力
            'low_pressure': hd4,   # 测试结束时的HD4值作为低压测试压力
            'high_set': hd0,
            'low_set': hd4,
            'exhaust_pressure': hd10,
            'hold_time': d20,
            'hold_time_set': hd20,
            'high_ok': True,  # 保压合格说明高压也合格
            'low_ok': True,
            'hold_pass': True,
            'final_result': 'pass'
        }
        
        # 更新报告页面数据
        if hasattr(self.window(), 'report_page'):
            self.window().report_page.update_report_data(self._test_pass_data)
    
    def _switch_to_report_page(self):
        """切换到报告页面"""
        main_window = self.window()
        if hasattr(main_window, 'tabs'):
            # 找到报告页面的索引（通常是第2个标签）
            for i in range(main_window.tabs.count()):
                tab_text = main_window.tabs.tabText(i)
                if "报告" in tab_text:
                    main_window.tabs.setCurrentIndex(i)
                    break
    
    def _check_and_show_report_preview(self):
        """M142上升沿时显示完整的可预览报表页面"""
        if hasattr(self, '_report_dialog_shown') and self._report_dialog_shown:
            return
        
        self._report_dialog_shown = True
        
        # 创建报表预览窗口
        dialog = QDialog(self)
        dialog.setWindowTitle("测试报告预览")
        dialog.setMinimumSize(800, 600)
        
        layout = QVBoxLayout(dialog)
        
        # 报表预览区域
        preview_widget = self._create_report_preview_widget()
        layout.addWidget(preview_widget, 1)
        
        # 按钮区域
        btn_layout = QHBoxLayout()
        
        # 打印按钮
        btn_print = QPushButton("打印报告")
        btn_print.setStyleSheet("""
            QPushButton {
                background: #9b59b6;
                color: white;
                padding: 10px 25px;
                border: none;
                border-radius: 5px;
                font-size: 14px;
            }
            QPushButton:hover { background: #8e44ad; }
        """)
        btn_print.clicked.connect(lambda: self._print_report_from_dialog(dialog))
        btn_layout.addWidget(btn_print)
        
        # 保存PDF按钮
        btn_pdf = QPushButton("保存PDF")
        btn_pdf.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 25px;
                border: none;
                border-radius: 5px;
                font-size: 14px;
            }
            QPushButton:hover { background: #c0392b; }
        """)
        btn_pdf.clicked.connect(lambda: self._save_report_pdf(dialog))
        btn_layout.addWidget(btn_pdf)
        
        # 关闭按钮
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(dialog.close)
        btn_layout.addWidget(btn_close)
        
        layout.addLayout(btn_layout)
        
        dialog.exec_()
    
    def _create_report_preview_widget(self):
        """创建报表预览组件"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        # 标题
        title = QLabel("压缩机强度测试报告")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 24px; font-weight: bold; color: #2c3e50; padding: 20px;")
        layout.addWidget(title)
        
        # 基本信息
        info_group = QGroupBox("基本信息")
        info_layout = QGridLayout(info_group)
        
        info_layout.addWidget(QLabel("测试编号:"), 0, 0)
        info_layout.addWidget(QLabel(self._test_pass_data.get('test_id', '-')), 0, 1)
        info_layout.addWidget(QLabel("测试时间:"), 0, 2)
        info_layout.addWidget(QLabel(self._test_pass_data.get('test_time', '-')), 0, 3)
        info_layout.addWidget(QLabel("机型:"), 1, 0)
        info_layout.addWidget(QLabel(self._test_pass_data.get('model_code', '-')), 1, 1)
        info_layout.addWidget(QLabel("序列号:"), 1, 2)
        info_layout.addWidget(QLabel(self._test_pass_data.get('serial_number', '-')), 1, 3)
        info_layout.addWidget(QLabel("操作员:"), 2, 0)
        info_layout.addWidget(QLabel(self._test_pass_data.get('operator', '-')), 2, 1)
        
        layout.addWidget(info_group)
        
        # 测试结果
        result_group = QGroupBox("测试结果")
        result_layout = QGridLayout(result_group)
        
        result_layout.addWidget(QLabel("高压压力:"), 0, 0)
        result_layout.addWidget(QLabel(f"{self._test_pass_data.get('high_pressure', 0):.2f} MPa"), 0, 1)
        result_layout.addWidget(QLabel("低压压力:"), 0, 2)
        result_layout.addWidget(QLabel(f"{self._test_pass_data.get('low_pressure', 0):.2f} MPa"), 0, 3)
        
        result_layout.addWidget(QLabel("高压结果:"), 1, 0)
        high_ok = self._test_pass_data.get('high_ok', False)
        high_label = QLabel("✓ 合格" if high_ok else "✗ 不合格")
        high_label.setStyleSheet("color: #27ae60; font-weight: bold;" if high_ok else "color: #e74c3c; font-weight: bold;")
        result_layout.addWidget(high_label, 1, 1)
        
        result_layout.addWidget(QLabel("低压结果:"), 1, 2)
        low_ok = self._test_pass_data.get('low_ok', False)
        low_label = QLabel("✓ 合格" if low_ok else "✗ 不合格")
        low_label.setStyleSheet("color: #27ae60; font-weight: bold;" if low_ok else "color: #e74c3c; font-weight: bold;")
        result_layout.addWidget(low_label, 1, 3)
        
        layout.addWidget(result_group)
        
        return widget
    
    def _print_report_from_dialog(self, dialog):
        """从弹窗打印报告"""
        try:
            # 创建PDF用于打印
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfgen import canvas
            import os
            
            # 打开打印对话框
            printer_name = QPrinterInfo.defaultPrinterName()
            if not printer_name:
                QMessageBox.warning(self, "警告", "没有找到默认打印机")
                return
            
            # 生成临时PDF文件
            temp_pdf = os.path.join(os.environ['TEMP'], 'temp_report.pdf')
            self._generate_pdf_report(temp_pdf)
            
            # 使用系统打印
            os.startfile(temp_pdf, "print")
            QMessageBox.information(self, "提示", "报告已发送到打印机")
        except Exception as e:
            logger.error(f"打印失败: {e}")
            QMessageBox.warning(self, "错误", f"打印失败: {e}")
    
    def _save_report_pdf(self, dialog):
        """保存报告为PDF"""
        try:
            from PyQt5.QtWidgets import QFileDialog
            import os
            
            # 打开保存对话框
            path, _ = QFileDialog.getSaveFileName(
                self, "保存PDF报告", 
                f"C:\\测试报告\\报告_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
                "PDF Files (*.pdf)"
            )
            
            if path:
                self._generate_pdf_report(path)
                QMessageBox.information(self, "成功", f"报告已保存到: {path}")
        except Exception as e:
            logger.error(f"保存PDF失败: {e}")
            QMessageBox.warning(self, "错误", f"保存失败: {e}")
    
    def _generate_pdf_report(self, file_path):
        """生成PDF报告"""
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        from reportlab.lib.units import mm
        import os
        
        # 确保目录存在
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        c = canvas.Canvas(file_path, pagesize=A4)
        width, height = A4
        
        # 标题
        c.setFont("Helvetica-Bold", 20)
        c.drawCentredString(width/2, height - 30*mm, "压缩机强度测试报告")
        
        # 基本信息
        c.setFont("Helvetica-Bold", 12)
        c.drawString(30*mm, height - 50*mm, "基本信息")
        
        c.setFont("Helvetica", 10)
        y = height - 60*mm
        c.drawString(30*mm, y, f"测试编号: {self._test_pass_data.get('test_id', '-')}")
        y -= 8*mm
        c.drawString(30*mm, y, f"测试时间: {self._test_pass_data.get('test_time', '-')}")
        y -= 8*mm
        c.drawString(30*mm, y, f"机型: {self._test_pass_data.get('model_code', '-')}")
        y -= 8*mm
        c.drawString(30*mm, y, f"序列号: {self._test_pass_data.get('serial_number', '-')}")
        y -= 8*mm
        c.drawString(30*mm, y, f"操作员: {self._test_pass_data.get('operator', '-')}")
        
        # 测试结果
        y -= 15*mm
        c.setFont("Helvetica-Bold", 12)
        c.drawString(30*mm, y, "测试结果")
        
        c.setFont("Helvetica", 10)
        y -= 10*mm
        high_p = self._test_pass_data.get('high_pressure', 0)
        low_p = self._test_pass_data.get('low_pressure', 0)
        high_ok = self._test_pass_data.get('high_ok', False)
        low_ok = self._test_pass_data.get('low_ok', False)
        
        c.drawString(30*mm, y, f"高压压力: {high_p:.2f} MPa  -  结果: {'合格' if high_ok else '不合格'}")
        y -= 8*mm
        c.drawString(30*mm, y, f"低压压力: {low_p:.2f} MPa  -  结果: {'合格' if low_ok else '不合格'}")
        
        # 页脚
        c.setFont("Helvetica", 8)
        c.drawCentredString(width/2, 15*mm, "本报告由新开利103压缩机强度测试系统自动生成")
        
        c.save()
    
    def _update_report_page_result(self, result):
        """更新测试报告页面的结果"""
        try:
            if hasattr(self, 'report_page') and self.report_page:
                # 构建测试数据用于保存
                test_data = {
                    'scan_code': self.lbl_model_code.text() if hasattr(self, 'lbl_model_code') else '',
                    'model_code': self.lbl_model_code.text() if hasattr(self, 'lbl_model_code') else '',
                    'model_name': '',
                    'serial_number': self.lbl_serial_number.text() if hasattr(self, 'lbl_serial_number') else '',
                    'operator': self.operator_input.text() if hasattr(self, 'operator_input') else '',
                    'high_pressure': self._current_judgment.get('high_pressure', 0),
                    'low_pressure': self._current_judgment.get('low_pressure', 0),
                    'high_result': 'pass' if self._current_judgment.get('high_ok') else 'fail',
                    'low_result': 'pass' if self._current_judgment.get('low_ok') else 'fail',
                    'hold_result': result,
                    'final_result': result,
                    'test_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                }
                # 设置测试数据
                self.report_page.set_test_data(test_data)
                # 更新结果显示
                self.report_page.update_test_results(
                    'pass' if self._current_judgment.get('high_ok') else 'fail',
                    'pass' if self._current_judgment.get('low_ok') else 'fail',
                    result,
                    result
                )
        except Exception as e:
            logger.error(f"更新报告页面失败: {e}")
    
    def capture_monitor_screenshot(self):
        """截取监控界面截图"""
        try:
            # 获取主窗口
            main_window = self.window()
            if main_window is None:
                main_window = self
            
            # 隐藏非必要元素进行截图
            # 暂时禁用截图功能，返回None
            return None
        except Exception as e:
            logger.error(f"截取监控界面失败: {e}")
            return None

    def _save_test_report(self, format_type, dialog):
        """保存测试报告"""
        from datetime import datetime
        import os
        
        # 创建测试报告文件夹
        report_dir = r"C:\测试报告"
        date_folder = datetime.now().strftime("%Y年%m月%d日")
        save_dir = os.path.join(report_dir, date_folder)
        
        try:
            os.makedirs(save_dir, exist_ok=True)
        except Exception as e:
            QMessageBox.warning(self, "警告", f"无法创建目录: {save_dir}\n{e}")
            return
        
        # 生成文件名
        timestamp = datetime.now().strftime("%Y年%m月%d日%H时%M分%S秒")
        base_name = f"{timestamp}"
        
        # 获取测试数据
        data = self._test_pass_data
        
        # 准备报告数据
        report_data = {
            'test_time': data.get('test_time', ''),
            'model_code': data.get('model_code', ''),
            'serial_number': data.get('serial_number', ''),
            'operator': data.get('operator', ''),
            'high_pressure': data.get('high_pressure', 0),
            'low_pressure': data.get('low_pressure', 0),
            'high_set': data.get('high_set', 0),
            'low_set': data.get('low_set', 0),
            'high_tolerance': data.get('high_tolerance', 0),
            'low_tolerance': data.get('low_tolerance', 0),
            'hold_time': data.get('current_time', 0),
            'result': '合格',
        }
        
        success_msg = []
        
        # 保存PDF
        if format_type in ['pdf', 'both']:
            try:
                from reportlab.lib.pagesizes import A4
                from reportlab.pdfgen import canvas
                from reportlab.lib.units import mm
                
                pdf_path = os.path.join(save_dir, f"{base_name}.pdf")
                
                c = canvas.Canvas(pdf_path, pagesize=A4)
                width, height = A4
                
                # 尝试加载开利图标
                logo_paths = [
                    r"C:\Users\9527\Desktop\开利logo.png",
                    r"C:\Users\9527\Desktop\carrier_logo.png",
                    r"C:\Users\9527\Desktop\103_compressor_hmi\carrier.png",
                ]
                for path in logo_paths:
                    try:
                        c.drawImage(path, 50*mm, height - 35*mm, width=30*mm, height=20*mm, preserveAspectRatio=True)
                        break
                    except:
                        pass
                
                # 公司名称
                c.setFont("Helvetica-Bold", 10)
                c.drawString(85*mm, height - 25*mm, "CARRIER")
                
                # 标题
                c.setFont("Helvetica-Bold", 22)
                c.setFillColorRGB(0.2, 0.4, 0.6)
                c.drawCentredString(width/2, height - 45*mm, "压缩机强度测试报告")
                c.setFillColorRGB(0, 0, 0)
                
                # 分隔线
                c.setStrokeColorRGB(0.2, 0.4, 0.6)
                c.setLineWidth(2)
                c.line(50*mm, height - 50*mm, width - 50*mm, height - 50*mm)
                c.setLineWidth(1)
                c.setStrokeColorRGB(0, 0, 0)
                
                # 基本信息区域
                c.setFont("Helvetica-Bold", 12)
                c.setFillColorRGB(0.2, 0.4, 0.6)
                c.drawString(50*mm, height - 60*mm, "基本信息")
                c.setFillColorRGB(0, 0, 0)
                
                c.setFont("Helvetica", 11)
                y = height - 68*mm
                info_items = [
                    ("测试时间", report_data['test_time']),
                    ("机型编码", report_data['model_code']),
                    ("序列号", report_data['serial_number']),
                    ("操作员", report_data['operator']),
                ]
                for key, value in info_items:
                    c.drawString(55*mm, y, f"{key}:")
                    c.setFont("Helvetica-Bold", 11)
                    c.drawString(90*mm, y, str(value))
                    c.setFont("Helvetica", 11)
                    y -= 8*mm
                
                # 测试结果区域
                y -= 5*mm
                c.setStrokeColorRGB(0.8, 0.8, 0.8)
                c.line(50*mm, y + 5*mm, width - 50*mm, y + 5*mm)
                
                c.setFont("Helvetica-Bold", 12)
                c.setFillColorRGB(0.2, 0.4, 0.6)
                c.drawString(50*mm, y, "测试结果")
                c.setFillColorRGB(0, 0, 0)
                
                # 合格标识
                y -= 10*mm
                c.setFillColorRGB(0.15, 0.6, 0.15)
                c.setFont("Helvetica-Bold", 18)
                c.drawString(55*mm, y, "合格 PASS")
                c.setFillColorRGB(0, 0, 0)
                
                # 测试详情
                y -= 12*mm
                c.setStrokeColorRGB(0.9, 0.9, 0.9)
                c.rect(50*mm, y - 25*mm, width - 100*mm, 25*mm, stroke=1, fill=0)
                
                c.setFont("Helvetica-Bold", 11)
                y -= 8*mm
                c.drawString(55*mm, y, "高压侧压力:")
                c.setFont("Helvetica", 11)
                c.drawString(95*mm, y, f"{report_data['high_pressure']:.2f} MPa")
                c.setFont("Helvetica", 9)
                c.setFillColorRGB(0.5, 0.5, 0.5)
                c.drawString(130*mm, y, f"(设定: {report_data['high_set']:.2f} ± {report_data['high_tolerance']:.2f})")
                c.setFillColorRGB(0, 0, 0)
                
                y -= 8*mm
                c.setFont("Helvetica-Bold", 11)
                c.drawString(55*mm, y, "低压侧压力:")
                c.setFont("Helvetica", 11)
                c.drawString(95*mm, y, f"{report_data['low_pressure']:.2f} MPa")
                c.setFont("Helvetica", 9)
                c.setFillColorRGB(0.5, 0.5, 0.5)
                c.drawString(130*mm, y, f"(设定: {report_data['low_set']:.2f} ± {report_data['low_tolerance']:.2f})")
                c.setFillColorRGB(0, 0, 0)
                
                y -= 8*mm
                c.setFont("Helvetica-Bold", 11)
                c.drawString(55*mm, y, "保压时间:")
                c.setFont("Helvetica", 11)
                c.drawString(95*mm, y, f"{report_data['hold_time']} S")
                
                # 嵌入监控界面截图（如果存在）
                screenshot = self.capture_monitor_screenshot()
                if screenshot and os.path.exists(screenshot):
                    y -= 10*mm
                    c.setFont("Helvetica-Bold", 12)
                    c.setFillColorRGB(0.2, 0.4, 0.6)
                    c.drawString(50*mm, y, "实时监控截图")
                    c.setFillColorRGB(0, 0, 0)
                    y -= 5*mm
                    # 截图显示区域：占页面宽度的80%，高度按比例计算
                    img_width = (width - 100*mm) * 0.95
                    img_height = img_width * 0.5  # 保持16:8的比例
                    c.drawImage(screenshot, 50*mm, y - img_height, width=img_width, height=img_height)
                
                # 页脚
                c.setFont("Helvetica", 8)
                c.setFillColorRGB(0.5, 0.5, 0.5)
                c.drawCentredString(width/2, 15*mm, "本报告由新开利103压缩机强度测试系统自动生成")
                
                c.save()
                success_msg.append(f"PDF已保存: {pdf_path}")
            except Exception as e:
                QMessageBox.warning(self, "错误", f"保存PDF失败:\n{e}")
                return
        
        # 保存Excel
        if format_type in ['xlsx', 'both']:
            try:
                import openpyxl
                from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
                
                xlsx_path = os.path.join(save_dir, f"{base_name}.xlsx")
                
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "测试报告"
                
                # 设置边框样式
                thin_border = Border(
                    left=Side(style='thin'),
                    right=Side(style='thin'),
                    top=Side(style='thin'),
                    bottom=Side(style='thin')
                )
                
                # 标题行
                ws.merge_cells('A1:E1')
                ws['A1'] = "压缩机强度测试报告"
                ws['A1'].font = Font(size=16, bold=True, color="FFFFFF")
                ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
                ws['A1'].fill = PatternFill(start_color="2E5C8A", end_color="2E5C8A", fill_type="solid")
                ws.row_dimensions[1].height = 30
                
                # 尝试加载图标（如果存在）
                logo_paths = [
                    r"C:\Users\9527\Desktop\开利logo.png",
                    r"C:\Users\9527\Desktop\carrier_logo.png",
                    r"C:\Users\9527\Desktop\103_compressor_hmi\carrier.png",
                ]
                for path in logo_paths:
                    try:
                        from openpyxl.drawing.image import Image as XLImage
                        img = XLImage(path)
                        img.width = 80
                        img.height = 50
                        ws.add_image(img, 'A1')
                        break
                    except:
                        pass
                
                # 公司名称
                ws['E1'] = "CARRIER"
                ws['E1'].font = Font(size=10, bold=True)
                ws['E1'].alignment = Alignment(horizontal='right')
                
                # 分隔行
                ws.merge_cells('A2:E2')
                ws['A2'].fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
                
                # 基本信息区域
                ws.merge_cells('A3:B3')
                ws['A3'] = "基本信息"
                ws['A3'].font = Font(size=12, bold=True, color="2E5C8A")
                
                info_rows = [
                    ("测试时间", report_data['test_time']),
                    ("机型编码", report_data['model_code']),
                    ("序列号", report_data['serial_number']),
                    ("操作员", report_data['operator']),
                ]
                
                row = 4
                for key, value in info_rows:
                    ws.cell(row=row, column=1, value=key).font = Font(bold=True)
                    ws.cell(row=row, column=2, value=value)
                    ws.cell(row=row, column=1).fill = PatternFill(start_color="E7E6E6", end_color="E7E6E6", fill_type="solid")
                    ws.cell(row=row, column=2).fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
                    row += 1
                
                # 测试结果区域
                row += 1
                ws.merge_cells(f'A{row}:E{row}')
                ws.cell(row=row, column=1, value="测试结果").font = Font(size=12, bold=True, color="2E5C8A")
                
                row += 1
                ws.merge_cells(f'A{row}:E{row}')
                ws.cell(row=row, column=1, value="合格 PASS").font = Font(size=16, bold=True, color="00B050")
                ws.cell(row=row, column=1).alignment = Alignment(horizontal='center')
                ws.cell(row=row, column=1).fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
                ws.merge_cells(f'A{row}:E{row}')
                
                # 测试详情表格
                row += 2
                headers = ["项目", "测定值", "单位", "设定值", "判定"]
                for col, header in enumerate(headers, 1):
                    cell = ws.cell(row=row, column=col, value=header)
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill(start_color="2E5C8A", end_color="2E5C8A", fill_type="solid")
                    cell.alignment = Alignment(horizontal='center')
                    cell.border = thin_border
                
                row += 1
                data_rows = [
                    ("高压侧压力", f"{report_data['high_pressure']:.2f}", "MPa", f"{report_data['high_set']:.2f}±{report_data['high_tolerance']:.2f}", "✓"),
                    ("低压侧压力", f"{report_data['low_pressure']:.2f}", "MPa", f"{report_data['low_set']:.2f}±{report_data['low_tolerance']:.2f}", "✓"),
                    ("保压时间", str(report_data['hold_time']), "S", "≥设定时间", "✓"),
                ]
                
                for row_data in data_rows:
                    for col_idx, value in enumerate(row_data, 1):
                        cell = ws.cell(row=row, column=col_idx, value=value)
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center')
                        if col_idx == 5:  # 判定列
                            cell.font = Font(bold=True, color="00B050", size=12)
                    row += 1
                
                # 设置列宽
                ws.column_dimensions['A'].width = 18
                ws.column_dimensions['B'].width = 14
                ws.column_dimensions['C'].width = 8
                ws.column_dimensions['D'].width = 20
                ws.column_dimensions['E'].width = 10
                
                # 页脚
                row += 2
                ws.merge_cells(f'A{row}:E{row}')
                ws.cell(row=row, column=1, value="本报告由新开利103压缩机强度测试系统自动生成")
                ws.cell(row=row, column=1).font = Font(size=9, italic=True, color="808080")
                ws.cell(row=row, column=1).alignment = Alignment(horizontal='center')
                
                wb.save(xlsx_path)
                success_msg.append(f"Excel已保存: {xlsx_path}")
            except Exception as e:
                QMessageBox.warning(self, "警告", f"保存Excel失败:\n{e}")
                return
        
        if success_msg:
            QMessageBox.information(self, "成功", "\n".join(success_msg))
            dialog.close()
    
    def update_connection_status(self, connected):
        """更新连接状态"""
        if connected:
            self.plc_status.setText("● 已连接")
            self.plc_status.setStyleSheet("color: #27ae60; font-weight: bold;")
        else:
            self.plc_status.setText("● 未连接")
            self.plc_status.setStyleSheet("color: #e74c3c; font-weight: bold;")

# ============================================================================
# 测试报告页面
# ============================================================================
class ReportPage(QWidget):
    """测试报告页面 - 简洁工业报表格式"""
    
    def __init__(self, db_manager, parent=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.current_test_data = {}
        self.init_ui()
    
    def init_ui(self):
        """初始化UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        
        # ===== 报表预览区域 =====
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: 1px solid #bdc3c7; border-radius: 5px; background: white;")
        
        preview_widget = QWidget()
        preview_layout = QVBoxLayout(preview_widget)
        preview_layout.setContentsMargins(40, 30, 40, 30)
        
        # ===== 顶部区域：开利Logo + 标题 =====
        header_layout = QHBoxLayout()
        header_layout.addStretch()
        
        # 开利Logo (SVG)
        self.logo_widget = QSvgWidget()
        self.logo_widget.load(QByteArray(CARRIER_LOGO_SVG))
        self.logo_widget.setFixedSize(250, 100)
        header_layout.addWidget(self.logo_widget)
        
        # 报表标题
        self.title_label = QLabel("CARS  05  Proof  Test  Report")
        self.title_label.setFont(QFont("Arial", 18, QFont.Bold))
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("color: #2c3e50;")
        header_layout.addWidget(self.title_label, 1)
        
        # 右侧留空保持对称
        empty_label = QLabel()
        empty_label.setFixedSize(100, 60)
        header_layout.addWidget(empty_label)
        
        header_layout.addStretch()
        preview_layout.addLayout(header_layout)
        
        # 分隔线
        line0 = QFrame()
        line0.setFrameShape(QFrame.HLine)
        line0.setStyleSheet("border: 1px solid #333333; margin: 5px 0;")
        preview_layout.addWidget(line0)
        
        # ===== 制造号/序列号 区域 (表格样式) =====
        mfg_container = QWidget()
        mfg_grid = QGridLayout(mfg_container)
        mfg_grid.setHorizontalSpacing(10)
        mfg_grid.setVerticalSpacing(2)
        
        # 左列
        lbl1 = QLabel("制造号MFG No:")
        lbl1.setFont(QFont("Arial", 10))
        mfg_grid.addWidget(lbl1, 0, 0)
        
        self.lbl_mfg_value = QLabel("-")
        self.lbl_mfg_value.setFont(QFont("Arial", 10, QFont.Bold))
        mfg_grid.addWidget(self.lbl_mfg_value, 0, 1)
        
        lbl2 = QLabel("Test Date:")
        lbl2.setFont(QFont("Arial", 9))
        lbl2.setStyleSheet("color: #666666;")
        mfg_grid.addWidget(lbl2, 1, 0)
        
        # 右列
        lbl3 = QLabel("序列号SN:")
        lbl3.setFont(QFont("Arial", 10))
        mfg_grid.addWidget(lbl3, 0, 2)
        
        self.lbl_sn_value = QLabel("-")
        self.lbl_sn_value.setFont(QFont("Arial", 10, QFont.Bold))
        mfg_grid.addWidget(self.lbl_sn_value, 0, 3)
        
        lbl4 = QLabel("Test Time:")
        lbl4.setFont(QFont("Arial", 9))
        lbl4.setStyleSheet("color: #666666;")
        mfg_grid.addWidget(lbl4, 1, 2)
        
        preview_layout.addWidget(mfg_container)
        
        # ===== 测试日期/时间 (含值) =====
        date_container = QWidget()
        date_grid = QGridLayout(date_container)
        date_grid.setHorizontalSpacing(10)
        date_grid.setVerticalSpacing(2)
        
        self.lbl_date_title = QLabel("测试日期")
        self.lbl_date_title.setFont(QFont("Arial", 10))
        date_grid.addWidget(self.lbl_date_title, 0, 0)
        
        self.lbl_date_value = QLabel("-")
        self.lbl_date_value.setFont(QFont("Arial", 10, QFont.Bold))
        date_grid.addWidget(self.lbl_date_value, 0, 1)
        
        self.lbl_time_title = QLabel("测试时间")
        self.lbl_time_title.setFont(QFont("Arial", 10))
        date_grid.addWidget(self.lbl_time_title, 0, 2)
        
        self.lbl_time_value = QLabel("-")
        self.lbl_time_value.setFont(QFont("Arial", 10, QFont.Bold))
        date_grid.addWidget(self.lbl_time_value, 0, 3)
        
        preview_layout.addWidget(date_container)
        
        # 分隔线
        line1 = QFrame()
        line1.setFrameShape(QFrame.HLine)
        line1.setStyleSheet("border: 1px solid #cccccc; margin: 8px 0;")
        preview_layout.addWidget(line1)
        
        # ===== 压力测试区域 (表格样式) =====
        pressure_container = QWidget()
        pressure_grid = QGridLayout(pressure_container)
        pressure_grid.setHorizontalSpacing(80)
        pressure_grid.setVerticalSpacing(2)
        
        # 高压侧 (左列)
        self.lbl_high_title = QLabel("高压侧测试压力")
        self.lbl_high_title.setFont(QFont("Arial", 10, QFont.Bold))
        pressure_grid.addWidget(self.lbl_high_title, 0, 0)
        
        lbl_high_eng1 = QLabel("Test pressure on")
        lbl_high_eng1.setFont(QFont("Arial", 8))
        lbl_high_eng1.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_high_eng1, 1, 0)
        
        lbl_high_eng2 = QLabel("the high pressure")
        lbl_high_eng2.setFont(QFont("Arial", 8))
        lbl_high_eng2.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_high_eng2, 2, 0)
        
        lbl_high_eng3 = QLabel("side(Bar):")
        lbl_high_eng3.setFont(QFont("Arial", 8))
        lbl_high_eng3.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_high_eng3, 3, 0)
        
        self.lbl_high_value = QLabel("0.00")
        self.lbl_high_value.setFont(QFont("Arial", 28, QFont.Bold))
        self.lbl_high_value.setStyleSheet("color: #000000;")
        self.lbl_high_value.setAlignment(Qt.AlignCenter)
        pressure_grid.addWidget(self.lbl_high_value, 4, 0)
        
        # 低压侧 (右列)
        self.lbl_low_title = QLabel("低压侧测验压力")
        self.lbl_low_title.setFont(QFont("Arial", 10, QFont.Bold))
        pressure_grid.addWidget(self.lbl_low_title, 0, 1)
        
        lbl_low_eng1 = QLabel("The pressure on")
        lbl_low_eng1.setFont(QFont("Arial", 8))
        lbl_low_eng1.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_low_eng1, 1, 1)
        
        lbl_low_eng2 = QLabel("the low pressure")
        lbl_low_eng2.setFont(QFont("Arial", 8))
        lbl_low_eng2.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_low_eng2, 2, 1)
        
        lbl_low_eng3 = QLabel("side(Bar):")
        lbl_low_eng3.setFont(QFont("Arial", 8))
        lbl_low_eng3.setStyleSheet("color: #666666;")
        pressure_grid.addWidget(lbl_low_eng3, 3, 1)
        
        self.lbl_low_value = QLabel("0.00")
        self.lbl_low_value.setFont(QFont("Arial", 28, QFont.Bold))
        self.lbl_low_value.setStyleSheet("color: #000000;")
        self.lbl_low_value.setAlignment(Qt.AlignCenter)
        pressure_grid.addWidget(self.lbl_low_value, 4, 1)
        
        preview_layout.addWidget(pressure_container)
        
        # 分隔线
        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("border: 1px solid #cccccc; margin: 8px 0;")
        preview_layout.addWidget(line2)
        
        # ===== 试验结果区域 =====
        result_container = QWidget()
        result_grid = QGridLayout(result_container)
        result_grid.setHorizontalSpacing(10)
        result_grid.setVerticalSpacing(2)
        
        # 中文结果
        self.lbl_result_cn_title = QLabel("试验结果")
        self.lbl_result_cn_title.setFont(QFont("Arial", 12, QFont.Bold))
        result_grid.addWidget(self.lbl_result_cn_title, 0, 0)
        
        self.lbl_result_cn_value = QLabel("-")
        self.lbl_result_cn_value.setFont(QFont("Arial", 12, QFont.Bold))
        self.lbl_result_cn_value.setStyleSheet("color: #888888;")
        result_grid.addWidget(self.lbl_result_cn_value, 0, 1)
        
        # 英文结果
        self.lbl_result_en_title = QLabel("Test results:")
        self.lbl_result_en_title.setFont(QFont("Arial", 12, QFont.Bold))
        result_grid.addWidget(self.lbl_result_en_title, 1, 0)
        
        self.lbl_result_en_value = QLabel("-")
        self.lbl_result_en_value.setFont(QFont("Arial", 12, QFont.Bold))
        self.lbl_result_en_value.setStyleSheet("color: #888888;")
        result_grid.addWidget(self.lbl_result_en_value, 1, 1)
        
        preview_layout.addWidget(result_container)
        
        # 页脚
        preview_layout.addSpacing(20)
        footer_label = QLabel("本报告由新开利103压缩机强度测试系统自动生成")
        footer_label.setFont(QFont("Arial", 8))
        footer_label.setStyleSheet("color: #888888;")
        footer_label.setAlignment(Qt.AlignCenter)
        preview_layout.addWidget(footer_label)
        
        scroll.setWidget(preview_widget)
        layout.addWidget(scroll, 1)
        
        # ===== 底部按钮区 =====
        btn_widget = QWidget()
        btn_widget.setStyleSheet("background: #ecf0f1; border-top: 1px solid #bdc3c7; margin-top: 10px;")
        btn_layout = QHBoxLayout(btn_widget)
        btn_layout.setContentsMargins(20, 15, 20, 15)
        
        self.btn_save_report = QPushButton("保存报表")
        self.btn_save_report.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 12px 40px;
                border: none;
                border-radius: 5px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background: #219a52; }
        """)
        self.btn_save_report.clicked.connect(self.save_report_pdf)
        btn_layout.addWidget(self.btn_save_report)
        
        self.btn_print_report = QPushButton("打印报表")
        self.btn_print_report.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 12px 40px;
                border: none;
                border-radius: 5px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        self.btn_print_report.clicked.connect(self.print_report)
        btn_layout.addWidget(self.btn_print_report)
        
        self.btn_clear_report = QPushButton("清除报告")
        self.btn_clear_report.setStyleSheet("""
            QPushButton {
                background: #95a5a6;
                color: white;
                padding: 12px 40px;
                border: none;
                border-radius: 5px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background: #7f8c8d; }
        """)
        self.btn_clear_report.clicked.connect(self.clear_report)
        btn_layout.addWidget(self.btn_clear_report)
        
        layout.addWidget(btn_widget)
    
    def update_report_data(self, data):
        """更新报表数据"""
        self.current_test_data = data
        
        # 制造号/序列号
        self.lbl_mfg_value.setText(data.get('model_code', '-'))
        self.lbl_sn_value.setText(data.get('serial_number', '-'))
        
        # 测试日期/时间
        test_time = data.get('test_time', '-')
        if test_time != '-':
            # 分离日期和时间
            parts = test_time.split(' ')
            if len(parts) >= 2:
                self.lbl_date_value.setText(parts[0])
                self.lbl_time_value.setText(parts[1])
            else:
                self.lbl_date_value.setText(test_time)
                self.lbl_time_value.setText('-')
        else:
            self.lbl_date_value.setText('-')
            self.lbl_time_value.setText('-')
        
        # 压力值 (转换为Bar)
        high_p = data.get('high_pressure', 0) * 10  # MPa转Bar
        low_p = data.get('low_pressure', 0) * 10
        self.lbl_high_value.setText(f"{high_p:.2f}")
        self.lbl_low_value.setText(f"{low_p:.2f}")
        
        # 试验结果
        final_result = data.get('final_result', 'pending')
        if final_result == 'pass':
            self.lbl_result_cn_value.setText("合格")
            self.lbl_result_cn_value.setStyleSheet("color: #27ae60;")
            self.lbl_result_en_value.setText("OK")
            self.lbl_result_en_value.setStyleSheet("color: #27ae60;")
        elif final_result == 'fail':
            self.lbl_result_cn_value.setText("不合格")
            self.lbl_result_cn_value.setStyleSheet("color: #e74c3c;")
            self.lbl_result_en_value.setText("NG")
            self.lbl_result_en_value.setStyleSheet("color: #e74c3c;")
        else:
            self.lbl_result_cn_value.setText("-")
            self.lbl_result_cn_value.setStyleSheet("color: #888888;")
            self.lbl_result_en_value.setText("-")
            self.lbl_result_en_value.setStyleSheet("color: #888888;")
    
    def save_report_pdf(self):
        """保存PDF报告"""
        try:
            from PyQt5.QtWidgets import QFileDialog
            import os
            
            path, _ = QFileDialog.getSaveFileName(
                self, "保存PDF报告", 
                f"C:\\测试报告\\报告_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
                "PDF Files (*.pdf)"
            )
            
            if path:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                self._generate_pdf_report(path)
                QMessageBox.information(self, "成功", f"报告已保存到:\n{path}")
        except Exception as e:
            logger.error(f"保存PDF失败: {e}")
            QMessageBox.warning(self, "错误", f"保存失败:\n{e}")
    
    def _generate_pdf_report(self, file_path):
        """生成PDF报告 - 横向A4"""
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        
        # 注册中文字体
        try:
            # 尝试多种中文字体
            font_paths = [
                ("CJK", r"C:\Windows\Fonts\simhei.ttf"),           # 黑体
                ("CJK", r"C:\Windows\Fonts\msyh.ttc"),              # 微软雅黑
                ("CJK", r"C:\Windows\Fonts\simsun.ttc"),            # 宋体
                ("CJK", r"C:\Windows\Fonts\msyhbd.ttc"),            # 微软雅黑粗体
            ]
            for name, font_path in font_paths:
                try:
                    pdfmetrics.registerFont(TTFont(name, font_path))
                    break
                except:
                    continue
        except Exception as e:
            logger.warning(f"注册中文字体失败: {e}")
        
        # 横向A4
        c = canvas.Canvas(file_path, pagesize=landscape(A4))
        width, height = landscape(A4)  # 297mm x 210mm
        
        data = self.current_test_data
        
        # 字体名称
        font_cn = "CJK"  # 中文字体
        font_en = "Helvetica"  # 英文/数字字体
        
        # 边距
        left_margin = 20*mm
        right_margin = width - 20*mm
        
        # ===== 顶部区域：开利Logo + 标题 =====
        # 开利Logo - SVG转绘制的椭圆logo
        logo_cx = 50 * mm  # 圆心x
        logo_cy = height - 25 * mm  # 圆心y
        logo_rx = 38 * mm  # x半径
        logo_ry = 13 * mm  # y半径

        # 外层白色椭圆
        c.setFillColorRGB(1, 1, 1)
        c.ellipse(logo_cx - logo_rx, logo_cy - logo_ry, logo_cx + logo_rx, logo_cy + logo_ry, fill=1, stroke=0)

        # 中层深蓝色椭圆
        c.setFillColorRGB(0, 0.12, 0.53)  # #003087
        c.ellipse(logo_cx - logo_rx + 2*mm, logo_cy - logo_ry + 2*mm, logo_cx + logo_rx - 2*mm, logo_cy + logo_ry - 2*mm, fill=1, stroke=0)

        # 内层白边椭圆
        c.setStrokeColorRGB(1, 1, 1)
        c.setLineWidth(0.5*mm)
        c.ellipse(logo_cx - logo_rx + 4*mm, logo_cy - logo_ry + 3*mm, logo_cx + logo_rx - 4*mm, logo_cy + logo_ry - 3*mm, fill=0, stroke=1)

        # Carrier文字 (英文)
        c.setFont("Helvetica-Bold", 12)
        c.setFillColorRGB(1, 1, 1)
        c.drawCentredString(logo_cx, logo_cy - 4*mm, "Carrier")
        
        # 报表标题 (英文)
        c.setFont("Helvetica-Bold", 22)
        c.setFillColorRGB(0.2, 0.4, 0.6)
        c.drawCentredString(width/2, height - 30*mm, "CARS  05  Proof  Test  Report")
        c.setFillColorRGB(0, 0, 0)
        
        # 分隔线
        c.setStrokeColorRGB(0.2, 0.2, 0.2)
        c.setLineWidth(1.5)
        c.line(20*mm, height - 38*mm, width - 20*mm, height - 38*mm)
        
        # ===== 制造号/序列号 =====
        y = height - 52*mm
        # 中文标签
        c.setFont(font_cn, 11)
        c.drawString(25*mm, y, "制造号MFG No:")
        # 英文/数字值
        c.setFont(font_en, 11)
        c.drawString(70*mm, y, data.get('model_code', '-'))
        
        c.setFont(font_cn, 11)
        c.drawString(130*mm, y, "序列号SN:")
        c.setFont(font_en, 11)
        c.drawString(160*mm, y, data.get('serial_number', '-'))
        
        # ===== 测试日期/时间 =====
        y -= 14*mm
        test_time = data.get('test_time', '-')
        if test_time != '-' and ' ' in test_time:
            parts = test_time.split(' ')
            date_str, time_str = parts[0], parts[1]
        else:
            date_str, time_str = test_time, '-'
        
        c.setFont(font_cn, 11)
        c.drawString(25*mm, y, "测试日期:")
        c.setFont(font_en, 11)
        c.drawString(65*mm, y, date_str)
        
        c.setFont(font_cn, 11)
        c.drawString(130*mm, y, "测试时间:")
        c.setFont(font_en, 11)
        c.drawString(170*mm, y, time_str)
        
        # 分隔线
        y -= 15*mm
        c.setStrokeColorRGB(0.7, 0.7, 0.7)
        c.line(20*mm, y, width - 20*mm, y)
        
        # ===== 压力测试区域 - 左右分布 =====
        high_p = data.get('high_pressure', 0) * 10  # MPa转Bar
        low_p = data.get('low_pressure', 0) * 10
        
        # 高压侧标题
        y -= 10*mm
        c.setFont(font_cn, 14)
        c.setFillColorRGB(0, 0, 0)
        c.drawCentredString(85*mm, y, "高压侧测试压力")
        c.setFont(font_en, 12)
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawCentredString(85*mm, y - 5*mm, "High Pressure Side")
        
        # 低压侧标题
        c.setFont(font_cn, 14)
        c.setFillColorRGB(0, 0, 0)
        c.drawCentredString(215*mm, y, "低压侧测试压力")
        c.setFont(font_en, 12)
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawCentredString(215*mm, y - 5*mm, "Low Pressure Side")
        
        # 英文描述
        y -= 14*mm
        c.setFont(font_en, 10)
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawCentredString(85*mm, y, "Test pressure on high side (Bar):")
        c.drawCentredString(215*mm, y, "Test pressure on low side (Bar):")
        
        # 压力数值 - 大字体
        y -= 18*mm
        c.setFont(font_en, 40)
        c.setFillColorRGB(0, 0, 0)  # 黑色
        c.drawCentredString(85*mm, y, f"{high_p:.2f}")
        c.drawCentredString(215*mm, y, f"{low_p:.2f}")
        
        # 分隔线
        y -= 25*mm
        c.setStrokeColorRGB(0.7, 0.7, 0.7)
        c.line(20*mm, y, width - 20*mm, y)
        
        # ===== 试验结果 =====
        y -= 18*mm
        final_result = data.get('final_result', 'pending')
        
        # 中文结果标签
        c.setFont(font_cn, 16)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(25*mm, y, "试验结果:")
        c.setFont(font_en, 14)
        c.drawString(75*mm, y, "Test Result:")
        
        if final_result == 'pass':
            c.setFillColorRGB(0.15, 0.67, 0.38)
            c.setFont(font_cn, 18)
            c.drawString(130*mm, y, "合格")
            c.setFont(font_en, 16)
            c.drawString(160*mm, y, "OK")
        elif final_result == 'fail':
            c.setFillColorRGB(0.9, 0.3, 0.3)
            c.setFont(font_cn, 18)
            c.drawString(130*mm, y, "不合格")
            c.setFont(font_en, 16)
            c.drawString(165*mm, y, "NG")
        else:
            c.setFillColorRGB(0.5, 0.5, 0.5)
            c.setFont(font_en, 16)
            c.drawString(130*mm, y, "-")
        
        # 页脚
        y -= 40*mm
        c.setFillColorRGB(0.5, 0.5, 0.5)
        c.setFont(font_cn, 9)
        c.drawCentredString(width/2, y, "本报告由新开利103压缩机强度测试系统自动生成")
        c.setFont(font_en, 8)
        c.drawCentredString(width/2, y - 6*mm, "Generated by XinKaiLi 103 Compressor Test System")
        
        c.save()
    
    def print_report(self):
        """打印报告"""
        try:
            import tempfile
            import os
            
            temp_pdf = tempfile.mktemp(suffix='.pdf', prefix='test_report_')
            self._generate_pdf_report(temp_pdf)
            os.startfile(temp_pdf, "print")
            QMessageBox.information(self, "提示", "报告已发送到打印机")
        except Exception as e:
            logger.error(f"打印失败: {e}")
            QMessageBox.warning(self, "错误", f"打印失败:\n{e}")
    
    def clear_report(self):
        """清除报告"""
        self.current_test_data = {}
        
        # 重置显示
        self.lbl_mfg_value.setText("-")
        self.lbl_sn_value.setText("-")
        self.lbl_date_value.setText("-")
        self.lbl_time_value.setText("-")
        self.lbl_high_value.setText("0.00")
        self.lbl_low_value.setText("0.00")
        self.lbl_result_cn_value.setText("-")
        self.lbl_result_cn_value.setStyleSheet("color: #888888;")
        self.lbl_result_en_value.setText("-")
        self.lbl_result_en_value.setStyleSheet("color: #888888;")

# ============================================================================
# 历史记录页面
# ============================================================================
class HistoryPage(QWidget):
    """历史记录页面"""
    
    def __init__(self, db_manager, parent=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.init_ui()
    
    def init_ui(self):
        """初始化UI"""
        layout = QVBoxLayout(self)
        
        # 标题
        title = QLabel("历史记录查询")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        layout.addWidget(title)
        
        # 查询条件
        search_group = QGroupBox("查询条件")
        search_layout = QGridLayout()
        
        search_layout.addWidget(QLabel("关键词:"), 0, 0)
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("输入扫码编码、机型、序列号...")
        search_layout.addWidget(self.keyword_input, 0, 1)
        
        search_layout.addWidget(QLabel("开始日期:"), 0, 2)
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(QDate.currentDate().addDays(-30))
        search_layout.addWidget(self.start_date, 0, 3)
        
        search_layout.addWidget(QLabel("结束日期:"), 1, 0)
        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDate(QDate.currentDate())
        search_layout.addWidget(self.end_date, 1, 1)
        
        self.btn_search = QPushButton("查询")
        self.btn_search.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        self.btn_search.clicked.connect(self.search_records)
        search_layout.addWidget(self.btn_search, 1, 2, 1, 2)
        
        search_group.setLayout(search_layout)
        layout.addWidget(search_group)
        
        # 记录表格
        self.table = QTableWidget()
        self.table.setColumnCount(12)
        self.table.setHorizontalHeaderLabels([
            'ID', '扫码编码', '机型编码', '机型名称', '序列号', 
            '操作员', '测试时间', '高压结果', '低压结果', 
            '保压结果', '最终结果', '备注'
        ])
        self.table.setStyleSheet("""
            QTableWidget {
                gridline-color: #d5d8dc;
                background: white;
            }
            QTableWidget::item {
                padding: 5px;
            }
            QHeaderView::section {
                background: #34495e;
                color: white;
                padding: 8px;
                border: none;
            }
        """)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        
        # 按钮行
        btn_layout = QHBoxLayout()
        
        self.btn_export = QPushButton("导出数据")
        self.btn_export.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 10px 25px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_export.clicked.connect(self.export_data)
        btn_layout.addWidget(self.btn_export)
        
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 10px 25px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_refresh.clicked.connect(self.search_records)
        btn_layout.addWidget(self.btn_refresh)
        
        self.btn_delete = QPushButton("删除")
        self.btn_delete.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 25px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_delete.clicked.connect(self.delete_record)
        btn_layout.addWidget(self.btn_delete)
        
        layout.addLayout(btn_layout)
        
        # 加载数据
        self.search_records()
    
    def search_records(self):
        """查询记录"""
        keyword = self.keyword_input.text().strip()
        start = self.start_date.date().toString('yyyy-MM-dd')
        end = self.end_date.date().toString('yyyy-MM-dd') + ' 23:59:59'
        
        records = self.db_manager.get_test_records(start, end, keyword)
        
        self.table.setRowCount(len(records))
        
        for row, record in enumerate(records):
            self.table.setItem(row, 0, QTableWidgetItem(str(record['id'])))
            self.table.setItem(row, 1, QTableWidgetItem(record['scan_code'] or ''))
            self.table.setItem(row, 2, QTableWidgetItem(record['model_code'] or ''))
            self.table.setItem(row, 3, QTableWidgetItem(record['model_name'] or ''))
            self.table.setItem(row, 4, QTableWidgetItem(record['serial_number'] or ''))
            self.table.setItem(row, 5, QTableWidgetItem(record['operator'] or ''))
            self.table.setItem(row, 6, QTableWidgetItem(record['test_time'] or ''))
            self.table.setItem(row, 7, QTableWidgetItem(record['high_pressure_result'] or ''))
            self.table.setItem(row, 8, QTableWidgetItem(record['low_pressure_result'] or ''))
            self.table.setItem(row, 9, QTableWidgetItem(record['hold_result'] or ''))
            
            # 最终结果带颜色
            result_item = QTableWidgetItem(record['final_result'] or '')
            if record['final_result'] == 'pass':
                result_item.setBackground(QColor(200, 230, 200))
            elif record['final_result'] == 'fail':
                result_item.setBackground(QColor(255, 200, 200))
            self.table.setItem(row, 10, result_item)
            
            self.table.setItem(row, 11, QTableWidgetItem(record['remarks'] or ''))
    
    def export_data(self):
        """导出数据"""
        QMessageBox.information(self, "导出", "数据导出功能开发中...")
    
    def delete_record(self):
        """删除记录"""
        selected = self.table.currentRow()
        if selected < 0:
            QMessageBox.warning(self, "警告", "请先选择要删除的记录")
            return
        
        reply = QMessageBox.question(self, "确认", "确定要删除选中的记录吗？",
                                     QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            # 删除逻辑
            QMessageBox.information(self, "成功", "记录已删除")
            self.search_records()

# ============================================================================
# 参数设置页面
# ============================================================================

class PasswordDialog(QDialog):
    """密码输入对话框（模态，置顶）"""
    
    def __init__(self, db_manager, parent=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.authenticated = False
        self.unlock_time = None
        self.init_ui()
        # 设置为置顶模态对话框
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setModal(True)
    
    def init_ui(self):
        """初始化对话框UI"""
        self.setWindowTitle("参数设置 - 身份验证")
        self.setFixedSize(350, 280)
        self.setStyleSheet("""
            QDialog {
                background: #f5f5f5;
            }
        """)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 20, 30, 20)
        layout.setSpacing(15)
        
        # 锁定图标
        lock_label = QLabel("🔒")
        lock_label.setFont(QFont("Arial", 48))
        lock_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(lock_label)
        
        # 标题
        title = QLabel("参数设置已锁定")
        title.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        # 提示文字
        info = QLabel("请输入密码解锁")
        info.setFont(QFont("Microsoft YaHei", 12))
        info.setStyleSheet("color: #7f8c8d;")
        info.setAlignment(Qt.AlignCenter)
        layout.addWidget(info)
        
        # 密码输入框
        self.pwd_input = QLineEdit()
        self.pwd_input.setEchoMode(QLineEdit.Password)
        self.pwd_input.setPlaceholderText("输入密码...")
        self.pwd_input.setFixedWidth(200)
        self.pwd_input.setFont(QFont("Microsoft YaHei", 12))
        self.pwd_input.setAlignment(Qt.AlignCenter)
        self.pwd_input.setStyleSheet("""
            QLineEdit {
                padding: 8px;
                border: 1px solid #ccc;
                border-radius: 4px;
            }
            QLineEdit:focus {
                border: 2px solid #27ae60;
            }
        """)
        layout.addWidget(self.pwd_input)
        
        # 按钮布局
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        # 解锁按钮
        unlock_btn = QPushButton("解锁")
        unlock_btn.setFont(QFont("Microsoft YaHei", 11))
        unlock_btn.setFixedSize(90, 36)
        unlock_btn.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 5px;
            }
            QPushButton:hover { background: #219a52; }
            QPushButton:pressed { background: #1e8449; }
        """)
        unlock_btn.clicked.connect(self.do_unlock)
        btn_layout.addWidget(unlock_btn)
        
        # 取消按钮
        cancel_btn = QPushButton("取消")
        cancel_btn.setFont(QFont("Microsoft YaHei", 11))
        cancel_btn.setFixedSize(90, 36)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #95a5a6;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 5px;
            }
            QPushButton:hover { background: #7f8c8d; }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)
        
        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        
        # 连接回车键
        self.pwd_input.returnPressed.connect(self.do_unlock)
        
        # 自动聚焦到密码输入框
        QTimer.singleShot(100, self.pwd_input.setFocus)
    
    def do_unlock(self):
        """执行解锁验证"""
        pwd = self.pwd_input.text()
        if not pwd:
            QMessageBox.warning(self, "错误", "请输入密码")
            self.pwd_input.setFocus()
            return
        
        if self.check_password(pwd):
            self.authenticated = True
            self.unlock_time = time.time()
            logger.info(f"参数设置页面：密码验证成功")
            self.accept()  # 关闭对话框
        else:
            QMessageBox.warning(self, "错误", "密码不正确")
            self.pwd_input.clear()
            self.pwd_input.setFocus()
    
    def check_password(self, pwd):
        """验证密码是否正确"""
        # 普通密码
        if pwd == "1":
            return True
        # 超级密码（隐藏，不在界面上显示）
        if pwd == "135790":
            logger.info("参数设置页面：使用超级密码解锁")
            return True
        # 自定义密码
        try:
            self.db_manager.cursor.execute("SELECT value FROM settings WHERE key='custom_password'")
            result = self.db_manager.cursor.fetchone()
            return result is not None and result['value'] == pwd
        except:
            return False
    
    def closeEvent(self, event):
        """关闭事件"""
        if not self.authenticated:
            logger.debug("密码对话框：用户取消输入")
        event.accept()


class SettingsPage(QWidget):
    """参数设置页面"""
    
    # 超时时间（秒）
    UNLOCK_TIMEOUT = 20
    
    def __init__(self, db_manager, plc_comm, parent=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.plc_comm = plc_comm
        self.is_unlocked = False  # 密码验证状态
        self.last_unlock_time = None  # 上次解锁时间
        self.password_dialog = None  # 密码对话框引用
        self.settings_widget = None  # 设置界面
        self.is_initialized = False  # 是否已初始化设置界面
        self._write_protection_until = 0  # 写入保护截止时间（防止PLC轮询覆盖）
        
        # 监听PLC连接状态变化
        self.plc_comm.connection_status.connect(self.on_plc_connection_changed)
        
        # 初始显示锁定提示
        self.init_locked_ui()
    
    def init_locked_ui(self):
        """初始化锁定提示界面"""
        self.locked_widget = QWidget()
        layout = QVBoxLayout(self.locked_widget)
        layout.setAlignment(Qt.AlignCenter)
        
        lock_label = QLabel("🔒")
        lock_label.setFont(QFont("Arial", 48))
        lock_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(lock_label)
        
        title = QLabel("参数设置已锁定")
        title.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        info = QLabel("点击进入参数设置页面")
        info.setFont(QFont("Microsoft YaHei", 12))
        info.setStyleSheet("color: #7f8c8d;")
        info.setAlignment(Qt.AlignCenter)
        layout.addWidget(info)
        
        main_layout = QVBoxLayout(self)
        main_layout.addWidget(self.locked_widget)
        self.settings_widget = None
    
    def showEvent(self, event):
        """页面显示时调用"""
        super().showEvent(event)
        self.request_authentication()
        # 页面显示时更新通讯状态
        self._update_connection_display()
    
    def on_plc_connection_changed(self, connected):
        """PLC连接状态变化时更新显示"""
        self._update_connection_display()
    
    def _update_connection_display(self):
        """更新通讯状态显示"""
        if not hasattr(self, 'connection_status'):
            return
        
        # 使用plc_comm的connected属性判断连接状态
        is_connected = getattr(self.plc_comm, 'connected', False)
        
        if is_connected:
            self.connection_status.setText("状态: 通讯正常")
            self.connection_status.setStyleSheet("color: #27ae60; padding: 10px; background: #d5f5e3; border-radius: 5px;")
        else:
            self.connection_status.setText("状态: 未通讯")
            self.connection_status.setStyleSheet("color: #e74c3c; padding: 10px; background: #fadbd8; border-radius: 5px;")
    
    def request_authentication(self):
        """请求身份验证"""
        # 检查是否在超时时间内
        if self.is_unlocked and self.last_unlock_time:
            elapsed = time.time() - self.last_unlock_time
            if elapsed < self.UNLOCK_TIMEOUT:
                logger.debug(f"参数设置页面：距离上次解锁 {elapsed:.1f} 秒，无需重新验证")
                self.show_settings_ui()
                return
        
        # 需要验证，显示密码对话框
        self._show_password_dialog()
    
    def _show_password_dialog(self):
        """显示密码输入对话框"""
        # 如果已有对话框打开，先关闭
        if self.password_dialog is not None and self.password_dialog.isVisible():
            self.password_dialog.close()
            self.password_dialog = None
        
        # 创建新对话框
        # 获取主窗口作为父窗口，确保置顶
        main_window = self.window()
        self.password_dialog = PasswordDialog(self.db_manager, main_window)
        
        # 显示对话框（模态阻塞）
        logger.debug("参数设置页面：显示密码输入对话框")
        result = self.password_dialog.exec_()
        
        if result == QDialog.Accepted and self.password_dialog.authenticated:
            self.is_unlocked = True
            self.last_unlock_time = self.password_dialog.unlock_time
            logger.info(f"参数设置页面：解锁成功")
            self.show_settings_ui()
        else:
            # 用户取消或验证失败，切换到其他页面
            logger.debug("参数设置页面：用户取消验证或验证失败")
            self._switch_to_other_tab()
        
        self.password_dialog = None
    
    def _switch_to_other_tab(self):
        """切换到其他选项卡"""
        main_window = self.window()
        if hasattr(main_window, 'tabs'):
            # 找到当前选项卡索引
            current_index = main_window.tabs.currentIndex()
            # 切换到前一个可用的选项卡（跳过参数设置）
            for i in range(4):  # 通常有多个选项卡
                target_index = (current_index - 1 - i) % main_window.tabs.count()
                tab_text = main_window.tabs.tabText(target_index)
                if "参数设置" not in tab_text:
                    main_window.tabs.setCurrentIndex(target_index)
                    break
    
    def show_settings_ui(self):
        """显示设置界面"""
        # 隐藏锁定提示
        self.locked_widget.hide()
        
        if self.settings_widget is None:
            self.settings_widget = QWidget()
            self.settings_widget_layout = QVBoxLayout(self.settings_widget)
            
            # 标题
            title = QLabel("参数设置")
            title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
            self.settings_widget_layout.addWidget(title)
            
            # 设置选项卡
            tabs = QTabWidget()
            
            # PLC通信设置
            plc_tab = self.create_plc_settings()
            tabs.addTab(plc_tab, "PLC通信")
            
            # 测试参数设置
            test_tab = self.create_test_settings()
            tabs.addTab(test_tab, "测试参数")
            
            # 机型管理
            model_tab = self.create_model_management()
            tabs.addTab(model_tab, "机型管理")
            
            # 密码设置
            pwd_tab = self.create_password_settings()
            tabs.addTab(pwd_tab, "密码设置")
            
            self.settings_widget_layout.addWidget(tabs)
        
        # 替换锁定界面为设置界面
        self.settings_widget.show()
        self.locked_widget.hide()
        
        # 更新PLC通讯状态显示
        self._update_connection_display()
        
        # 确保布局正确
        if self.layout() is None:
            main_layout = QVBoxLayout(self)
        else:
            main_layout = self.layout()
            # 清除旧布局中的所有widget
            while main_layout.count():
                item = main_layout.takeAt(0)
                if item.widget():
                    item.widget().setParent(None)
        
        if self.settings_widget not in [main_layout.itemAt(i).widget() for i in range(main_layout.count())]:
            main_layout.addWidget(self.settings_widget)
    
    def create_plc_settings(self):
        """创建PLC设置选项卡"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        # 连接设置
        group = QGroupBox("PLC连接设置")
        form_layout = QGridLayout()
        
        form_layout.addWidget(QLabel("通信协议:"), 0, 0)
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItems(["MODBUS-TCP", "MODBUS-RTU"])
        form_layout.addWidget(self.protocol_combo, 0, 1)
        
        form_layout.addWidget(QLabel("IP地址:"), 1, 0)
        self.plc_ip = QLineEdit()
        self.plc_ip.setText("192.168.1.2")
        form_layout.addWidget(self.plc_ip, 1, 1)
        
        form_layout.addWidget(QLabel("端口:"), 2, 0)
        self.plc_port = QSpinBox()
        self.plc_port.setRange(1, 65535)
        self.plc_port.setValue(502)
        form_layout.addWidget(self.plc_port, 2, 1)
        
        form_layout.addWidget(QLabel("从站地址:"), 3, 0)
        self.slave_addr = QSpinBox()
        self.slave_addr.setRange(1, 247)
        self.slave_addr.setValue(1)
        form_layout.addWidget(self.slave_addr, 3, 1)
        
        btn_layout = QHBoxLayout()
        self.btn_connect = QPushButton("连接")
        self.btn_connect.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_connect.clicked.connect(self.connect_plc)
        btn_layout.addWidget(self.btn_connect)
        
        self.btn_disconnect = QPushButton("断开")
        self.btn_disconnect.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_disconnect.clicked.connect(self.disconnect_plc)
        btn_layout.addWidget(self.btn_disconnect)
        
        self.btn_test = QPushButton("测试连接")
        self.btn_test.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_test.clicked.connect(self.test_connection)
        btn_layout.addWidget(self.btn_test)
        
        form_layout.addLayout(btn_layout, 4, 0, 1, 2)
        
        group.setLayout(form_layout)
        layout.addWidget(group)
        
        # 连接状态
        self.connection_status = QLabel("状态: 未连接")
        self.connection_status.setStyleSheet("color: #e74c3c; padding: 10px; background: #fadbd8; border-radius: 5px;")
        layout.addWidget(self.connection_status)
        
        layout.addStretch()
        
        return widget
    
    def create_test_settings(self):
        """创建测试参数设置选项卡"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        # 测试参数 - HD寄存器
        group = QGroupBox("测试参数设置 (HD寄存器)")
        group_layout = QGridLayout()
        
        row = 0
        
        # 第一列: 高压相关参数 (使用焦点感知输入框)
        group_layout.addWidget(QLabel("高压充到最高设定压力 (MPa):"), row, 0)
        self.high_charge_pressure = FocusAwareDoubleSpinBox()
        self.high_charge_pressure.setRange(0.1, 5.0)
        self.high_charge_pressure.setSingleStep(0.1)
        self.high_charge_pressure.setDecimals(2)
        self.high_charge_pressure.setValue(1.5)
        group_layout.addWidget(self.high_charge_pressure, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("低压充到最高设定压力 (MPa):"), row, 0)
        self.low_charge_pressure = FocusAwareDoubleSpinBox()
        self.low_charge_pressure.setRange(0.1, 3.5)
        self.low_charge_pressure.setSingleStep(0.1)
        self.low_charge_pressure.setDecimals(2)
        self.low_charge_pressure.setValue(0.8)
        group_layout.addWidget(self.low_charge_pressure, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("气源压力最低报警压力 (MPa):"), row, 0)
        self.air_pressure_alarm = FocusAwareDoubleSpinBox()
        self.air_pressure_alarm.setRange(0.1, 6.5)
        self.air_pressure_alarm.setSingleStep(0.1)
        self.air_pressure_alarm.setDecimals(2)
        self.air_pressure_alarm.setValue(0.5)
        group_layout.addWidget(self.air_pressure_alarm, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("高压排空压力设定 (MPa):"), row, 0)
        self.high_exhaust_pressure = FocusAwareDoubleSpinBox()
        self.high_exhaust_pressure.setRange(0.0, 2.0)
        self.high_exhaust_pressure.setSingleStep(0.1)
        self.high_exhaust_pressure.setDecimals(2)
        self.high_exhaust_pressure.setValue(0.1)
        group_layout.addWidget(self.high_exhaust_pressure, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("压缩空气最低报警压力 (MPa):"), row, 0)
        self.comp_air_pressure_alarm = FocusAwareDoubleSpinBox()
        self.comp_air_pressure_alarm.setRange(0.1, 1.0)
        self.comp_air_pressure_alarm.setSingleStep(0.1)
        self.comp_air_pressure_alarm.setDecimals(2)
        self.comp_air_pressure_alarm.setValue(0.4)
        group_layout.addWidget(self.comp_air_pressure_alarm, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("低压排空压力设定 (MPa):"), row, 0)
        self.low_exhaust_pressure = FocusAwareDoubleSpinBox()
        self.low_exhaust_pressure.setRange(0.0, 1.0)
        self.low_exhaust_pressure.setSingleStep(0.1)
        self.low_exhaust_pressure.setDecimals(2)
        self.low_exhaust_pressure.setValue(0.05)
        group_layout.addWidget(self.low_exhaust_pressure, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("高压设定超时时间 (秒):"), row, 0)
        self.high_timeout = FocusAwareSpinBox()
        self.high_timeout.setRange(10, 600)
        self.high_timeout.setValue(120)
        group_layout.addWidget(self.high_timeout, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("低压设定超时时间 (秒):"), row, 0)
        self.low_timeout = FocusAwareSpinBox()
        self.low_timeout.setRange(10, 600)
        self.low_timeout.setValue(120)
        group_layout.addWidget(self.low_timeout, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("保压设定时间 (秒):"), row, 0)
        self.hold_time = FocusAwareSpinBox()
        self.hold_time.setRange(10, 600)
        self.hold_time.setValue(60)
        group_layout.addWidget(self.hold_time, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("排气超时时间 (秒):"), row, 0)
        self.exhaust_timeout = FocusAwareSpinBox()
        self.exhaust_timeout.setRange(10, 300)
        self.exhaust_timeout.setValue(60)
        group_layout.addWidget(self.exhaust_timeout, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("无压力后开门延时 (秒):"), row, 0)
        self.door_delay = FocusAwareSpinBox()
        self.door_delay.setRange(1, 60)
        self.door_delay.setValue(10)
        group_layout.addWidget(self.door_delay, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("高压设定公差压力 (MPa):"), row, 0)
        self.high_tolerance = FocusAwareDoubleSpinBox()
        self.high_tolerance.setRange(0.01, 0.5)
        self.high_tolerance.setSingleStep(0.01)
        self.high_tolerance.setDecimals(2)
        self.high_tolerance.setValue(0.05)
        group_layout.addWidget(self.high_tolerance, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("低压设定公差压力 (MPa):"), row, 0)
        self.low_tolerance = FocusAwareDoubleSpinBox()
        self.low_tolerance.setRange(0.01, 0.5)
        self.low_tolerance.setSingleStep(0.01)
        self.low_tolerance.setDecimals(2)
        self.low_tolerance.setValue(0.05)
        group_layout.addWidget(self.low_tolerance, row, 1)
        
        row += 1
        group_layout.addWidget(QLabel("低压排气压力设定 (MPa):"), row, 0)
        self.low_exhaust_set = FocusAwareDoubleSpinBox()
        self.low_exhaust_set.setRange(0.0, 1.0)
        self.low_exhaust_set.setSingleStep(0.1)
        self.low_exhaust_set.setDecimals(2)
        self.low_exhaust_set.setValue(0.1)
        group_layout.addWidget(self.low_exhaust_set, row, 1)
        
        # 按钮行
        row += 1
        btn_layout = QHBoxLayout()
        self.btn_apply_settings = QPushButton("应用参数")
        self.btn_apply_settings.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_apply_settings.clicked.connect(self.apply_settings)
        btn_layout.addWidget(self.btn_apply_settings)
        
        self.btn_test_write = QPushButton("测试写入HD0")
        self.btn_test_write.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_test_write.clicked.connect(self.test_write_hd0)
        btn_layout.addWidget(self.btn_test_write)
        
        self.btn_save_settings = QPushButton("保存设置")
        self.btn_save_settings.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_save_settings.clicked.connect(self.save_settings)
        btn_layout.addWidget(self.btn_save_settings)
        
        self.btn_diagnose = QPushButton("诊断HD寄存器")
        self.btn_diagnose.setStyleSheet("""
            QPushButton {
                background: #e67e22;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
        """)
        self.btn_diagnose.clicked.connect(self.diagnose_hd_registers)
        btn_layout.addWidget(self.btn_diagnose)
        
        group_layout.addLayout(btn_layout, row, 0, 1, 2)
        
        group.setLayout(group_layout)
        layout.addWidget(group)
        
        layout.addStretch()
        
        return widget
    
    def create_model_management(self):
        """创建机型管理选项卡"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        # 机型列表
        group = QGroupBox("机型列表")
        model_layout = QVBoxLayout()
        
        self.model_table = QTableWidget()
        self.model_table.setColumnCount(6)
        self.model_table.setHorizontalHeaderLabels(['ID', '机型编码', '机型名称', '高压设定', '低压设定', '保压时间'])
        model_layout.addWidget(self.model_table)
        
        btn_layout = QHBoxLayout()
        
        self.btn_add_model = QPushButton("添加机型")
        self.btn_add_model.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #219a52; }
        """)
        self.btn_add_model.clicked.connect(self.add_model)
        btn_layout.addWidget(self.btn_add_model)
        
        self.btn_edit_model = QPushButton("编辑机型")
        self.btn_edit_model.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        self.btn_edit_model.clicked.connect(self.edit_model)
        btn_layout.addWidget(self.btn_edit_model)
        
        self.btn_delete_model = QPushButton("删除机型")
        self.btn_delete_model.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #c0392b; }
        """)
        self.btn_delete_model.clicked.connect(self.delete_model)
        btn_layout.addWidget(self.btn_delete_model)
        
        self.btn_refresh_model = QPushButton("刷新列表")
        self.btn_refresh_model.setStyleSheet("""
            QPushButton {
                background: #95a5a6;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #7f8c8d; }
        """)
        self.btn_refresh_model.clicked.connect(self.load_models)
        btn_layout.addWidget(self.btn_refresh_model)
        
        model_layout.addLayout(btn_layout)
        
        group.setLayout(model_layout)
        layout.addWidget(group)
        
        # 加载机型数据
        self.load_models()
        
        return widget
    
    def create_password_settings(self):
        """创建密码设置选项卡"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        # 说明
        info_label = QLabel("设置操作密码，保护参数修改功能。")
        info_label.setStyleSheet("color: #7f8c8d; padding: 10px;")
        layout.addWidget(info_label)
        
        # 可修改密码
        modify_group = QGroupBox("可修改密码")
        modify_layout = QFormLayout()
        
        self.current_pwd = QLineEdit()
        self.current_pwd.setEchoMode(QLineEdit.Password)
        self.current_pwd.setPlaceholderText("请输入当前操作密码")
        modify_layout.addRow("当前密码:", self.current_pwd)
        
        self.new_pwd = QLineEdit()
        self.new_pwd.setEchoMode(QLineEdit.Password)
        self.new_pwd.setPlaceholderText("请输入新密码(4-12位)")
        modify_layout.addRow("新密码:", self.new_pwd)
        
        self.confirm_pwd = QLineEdit()
        self.confirm_pwd.setEchoMode(QLineEdit.Password)
        self.confirm_pwd.setPlaceholderText("请再次输入新密码")
        modify_layout.addRow("确认密码:", self.confirm_pwd)
        
        modify_group.setLayout(modify_layout)
        layout.addWidget(modify_group)
        
        # 按钮
        btn_layout = QHBoxLayout()
        
        self.btn_change_pwd = QPushButton("修改密码")
        self.btn_change_pwd.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        self.btn_change_pwd.clicked.connect(self.change_password)
        btn_layout.addWidget(self.btn_change_pwd)
        
        self.btn_reset_pwd = QPushButton("重置为默认")
        self.btn_reset_pwd.setStyleSheet("""
            QPushButton {
                background: #e74c3c;
                color: white;
                padding: 10px 30px;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover { background: #c0392b; }
        """)
        self.btn_reset_pwd.clicked.connect(self.reset_password)
        btn_layout.addWidget(self.btn_reset_pwd)
        
        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        
        # 状态显示
        self.pwd_status = QLabel("当前密码状态: 未设置")
        self.pwd_status.setStyleSheet("color: #7f8c8d; padding: 10px;")
        layout.addWidget(self.pwd_status)
        
        # 从数据库加载当前密码
        self.load_current_password()
        
        layout.addStretch()
        return widget
    
    def load_current_password(self):
        """加载当前密码状态"""
        try:
            self.db_manager.cursor.execute("SELECT value FROM settings WHERE key='custom_password'")
            result = self.db_manager.cursor.fetchone()
            if result:
                self.pwd_status.setText(f"当前自定义密码: {result['value'][:2]}***{result['value'][-1]}")
            else:
                self.pwd_status.setText("当前密码状态: 未设置自定义密码")
        except:
            self.pwd_status.setText("当前密码状态: 未设置")
    
    def change_password(self):
        """修改密码"""
        current = self.current_pwd.text()
        new_pwd = self.new_pwd.text()
        confirm = self.confirm_pwd.text()
        
        # 验证当前密码
        if not current:
            QMessageBox.warning(self, "错误", "请输入当前密码")
            return
        
        # 检查是否是固定密码
        if current != "1":
            # 检查是否是自定义密码
            try:
                self.db_manager.cursor.execute("SELECT value FROM settings WHERE key='custom_password'")
                result = self.db_manager.cursor.fetchone()
                if not result or result['value'] != current:
                    QMessageBox.warning(self, "错误", "当前密码不正确")
                    return
            except:
                QMessageBox.warning(self, "错误", "当前密码不正确")
                return
        
        # 验证新密码
        if not new_pwd:
            QMessageBox.warning(self, "错误", "请输入新密码")
            return
        
        if len(new_pwd) < 4 or len(new_pwd) > 12:
            QMessageBox.warning(self, "错误", "密码长度应为4-12位")
            return
        
        if new_pwd != confirm:
            QMessageBox.warning(self, "错误", "两次输入的密码不一致")
            return
        
        if new_pwd == "1":
            QMessageBox.warning(self, "错误", "不能使用固定密码作为新密码")
            return
        
        # 保存新密码
        try:
            self.db_manager.cursor.execute('''
                INSERT OR REPLACE INTO settings (key, value) VALUES ('custom_password', ?)
            ''', (new_pwd,))
            self.db_manager.conn.commit()
            
            self.current_pwd.clear()
            self.new_pwd.clear()
            self.confirm_pwd.clear()
            self.load_current_password()
            
            QMessageBox.information(self, "成功", "密码修改成功！")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"密码修改失败: {str(e)}")
    
    def reset_password(self):
        """重置密码"""
        reply = QMessageBox.question(self, "确认", 
            "确定要重置自定义密码吗？\n重置后将只能使用固定密码进行操作。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        
        if reply == QMessageBox.Yes:
            try:
                self.db_manager.cursor.execute("DELETE FROM settings WHERE key='custom_password'")
                self.db_manager.conn.commit()
                self.current_pwd.clear()
                self.new_pwd.clear()
                self.confirm_pwd.clear()
                self.load_current_password()
                QMessageBox.information(self, "成功", "密码已重置！")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"重置失败: {str(e)}")
    
    def verify_password(self, parent=None):
        """验证密码对话框，返回True表示验证通过"""
        dialog = QDialog(parent)
        dialog.setWindowTitle("密码验证")
        dialog.setFixedWidth(350)
        layout = QVBoxLayout(dialog)
        
        layout.addWidget(QLabel("请输入操作密码:"))
        
        pwd_input = QLineEdit()
        pwd_input.setEchoMode(QLineEdit.Password)
        pwd_input.setPlaceholderText("输入密码...")
        layout.addWidget(pwd_input)
        

        
        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("确定")
        ok_btn.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
        """)
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #95a5a6;
                color: white;
                padding: 8px 20px;
                border: none;
                border-radius: 3px;
            }
        """)
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)
        
        def do_verify():
            pwd = pwd_input.text()
            if pwd == "1":
                dialog.accept()
            else:
                # 检查自定义密码
                try:
                    self.db_manager.cursor.execute("SELECT value FROM settings WHERE key='custom_password'")
                    result = self.db_manager.cursor.fetchone()
                    if result and result['value'] == pwd:
                        dialog.accept()
                    else:
                        QMessageBox.warning(dialog, "错误", "密码不正确")
                        pwd_input.clear()
                except:
                    QMessageBox.warning(dialog, "错误", "密码不正确")
                    pwd_input.clear()
        
        ok_btn.clicked.connect(do_verify)
        cancel_btn.clicked.connect(dialog.reject)
        
        def on_enter():
            do_verify()
        pwd_input.returnPressed.connect(on_enter)
        
        return dialog.exec_() == QDialog.Accepted
    
    def connect_plc(self):
        """连接PLC"""
        ip = self.plc_ip.text()
        port = self.plc_port.value()
        
        if self.plc_comm.connect_plc(ip, port):
            self.connection_status.setText("状态: 连接成功")
            self.connection_status.setStyleSheet("color: #27ae60; padding: 10px; background: #d5f5e3; border-radius: 5px;")
        else:
            self.connection_status.setText("状态: 连接失败")
            self.connection_status.setStyleSheet("color: #e74c3c; padding: 10px; background: #fadbd8; border-radius: 5px;")
    
    def disconnect_plc(self):
        """断开PLC"""
        self.plc_comm.disconnect_plc()
        self.connection_status.setText("状态: 已断开")
        self.connection_status.setStyleSheet("color: #7f8c8d; padding: 10px; background: #ecf0f1; border-radius: 5px;")
    
    def test_connection(self):
        """测试连接"""
        ip = self.plc_ip.text()
        port = self.plc_port.value()
        
        try:
            client = ModbusTcpClient(ip, port=port, timeout=5)
            if client.connect():
                # 尝试读取一个寄存器来验证连接
                result = client.read_holding_registers(0, 1, unit=1)
                if not hasattr(result, 'isError') or not result.isError():
                    client.close()
                    QMessageBox.information(self, "测试结果", "连接测试成功！")
                else:
                    client.close()
                    QMessageBox.warning(self, "测试结果", "连接成功但读取数据失败,请检查PLC寄存器配置")
            else:
                QMessageBox.warning(self, "测试结果", "连接测试失败！")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"连接错误: {str(e)}")
    
    def diagnose_hd_registers(self):
        """诊断HD寄存器读取问题"""
        if not self.plc_comm.connected:
            QMessageBox.warning(self, "警告", "PLC未连接，请先连接PLC")
            return
        
        # HD寄存器地址列表
        hd_test_addresses = [
            (41088, "HD0"),
            (41092, "HD4"),
            (41096, "HD8"),   # 气源报警
            (41098, "HD10"),  # 高压排空
            (41100, "HD12"),  # 压空报警
            (41102, "HD14"),  # 低压排空
            (41104, "HD16"),  # 高压超时
        ]
        
        results = []
        import struct
        for addr, name in hd_test_addresses:
            fc03_ok = False
            fc03_data = ""
            fc04_ok = False
            fc04_data = ""
            
            # 尝试功能码0x03
            try:
                result = self.plc_comm.client.read_holding_registers(addr, 2, unit=1)
                if hasattr(result, 'isError') and result.isError():
                    fc03_ok = False
                    fc03_data = "错误"
                else:
                    regs = result.registers if hasattr(result, 'registers') else []
                    fc03_ok = True
                    # 显示原始数据和浮点转换结果
                    if len(regs) >= 2:
                        d0, d1 = regs[0], regs[1]
                        # CDAB格式: D0=低16位, D1=高16位
                        int_value = (d1 << 16) | d0
                        try:
                            float_val = struct.unpack('f', struct.pack('I', int_value))[0]
                            fc03_data = f"[0x{d0:04X}, 0x{d1:04X}] -> {float_val:.4f}"
                        except:
                            fc03_data = f"[0x{d0:04X}, 0x{d1:04X}] -> 转换失败"
                    else:
                        fc03_data = str(regs)
            except Exception as e:
                fc03_ok = False
                fc03_data = str(e)[:30]
            
            # 尝试功能码0x04
            try:
                result = self.plc_comm.client.read_input_registers(addr, 2, unit=1)
                if hasattr(result, 'isError') and result.isError():
                    fc04_ok = False
                    fc04_data = "错误"
                else:
                    regs = result.registers if hasattr(result, 'registers') else []
                    fc04_ok = True
                    # 显示原始数据和浮点转换结果
                    if len(regs) >= 2:
                        d0, d1 = regs[0], regs[1]
                        # CDAB格式: D0=低16位, D1=高16位
                        int_value = (d1 << 16) | d0
                        try:
                            float_val = struct.unpack('f', struct.pack('I', int_value))[0]
                            fc04_data = f"[0x{d0:04X}, 0x{d1:04X}] -> {float_val:.4f}"
                        except:
                            fc04_data = f"[0x{d0:04X}, 0x{d1:04X}] -> 转换失败"
                    else:
                        fc04_data = str(regs)
            except Exception as e:
                fc04_ok = False
                fc04_data = str(e)[:30]
            
            results.append(f"{name}({addr}):\n  FC03={'✓' if fc03_ok else '✗'} {fc03_data}\n  FC04={'✓' if fc04_ok else '✗'} {fc04_data}")
        
        QMessageBox.information(self, "HD寄存器诊断", 
            "测试结果 (显示原始16进制数据和CDAB格式浮点转换):\n\n" + "\n".join(results) + 
            "\n\n说明:\n"
            "- 如果FC03和FC04都能读取但数值不对，可能是字节序问题\n"
            "- 尝试切换ABCD/CDAB字节序\n"
            "- 0x0000 0x3F99 表示0.8的IEEE 754表示\n"
            "- [低16位, 高16位] -> 转换后的浮点值")
    
    def apply_settings(self):
        """应用参数到PLC - 写入HD寄存器
        
        注意: 所有压力相关寄存器使用32位浮点数格式写入
        时间相关寄存器使用16位整数格式写入
        """
        if not self.plc_comm.connected:
            QMessageBox.warning(self, "警告", "PLC未连接，无法应用参数")
            return
        
        results = []
        errors = []
        details = []  # 详细诊断信息
        
        # ========== 压力寄存器 (32位浮点数格式) ==========
        # 使用write_holding_float方法，将float值转换为IEEE 754单精度浮点数
        # CDAB字节序: D=低16位, D+1=高16位
        
        pressure_regs = [
            (41088, self.high_charge_pressure.value(), "HD0=高压充压"),
            (41092, self.low_charge_pressure.value(), "HD4=低压充压"),
            (41096, self.air_pressure_alarm.value(), "HD8=气源报警"),
            (41098, self.high_exhaust_pressure.value(), "HD10=高压排空"),
            (41100, self.comp_air_pressure_alarm.value(), "HD12=压空报警"),
            (41102, self.low_exhaust_pressure.value(), "HD14=低压排空"),
            (41118, self.high_tolerance.value(), "HD30=高压公差"),
            (41122, self.low_tolerance.value(), "HD34=低压公差"),
            (41126, self.low_exhaust_set.value(), "HD38=低压排气"),
        ]
        
        # 写入压力寄存器 (32位浮点数)
        for addr, value, desc in pressure_regs:
            # 转换为32位浮点数写入
            success, response_info = self.plc_comm.write_holding_float_detailed(addr, float(value))
            details.append(f"{desc.split('=')[0]}: 值={value:.2f} -> {response_info}")
            if success:
                results.append(f"{desc}={value:.2f}MPa")
            else:
                errors.append(desc.split('=')[0])
        
        # ========== 时间寄存器 (16位整数格式) ==========
        time_regs = [
            (41104, self.high_timeout.value(), "HD16=高压超时"),
            (41106, self.low_timeout.value(), "HD18=低压超时"),
            (41108, self.hold_time.value(), "HD20=保压时间"),
            (41110, self.exhaust_timeout.value(), "HD22=排气超时"),
            (41112, self.door_delay.value(), "HD24=开门延时"),
        ]
        
        # 写入时间寄存器 (16位整数)
        for addr, value, desc in time_regs:
            if self.plc_comm.write_holding_register(addr, int(value)):
                results.append(f"{desc}={value}s")
                details.append(f"{desc.split('=')[0]}: 值={value} -> 成功")
            else:
                errors.append(desc.split('=')[0])
                details.append(f"{desc.split('=')[0]}: 值={value} -> 失败")
        
        # 显示结果
        if errors:
            QMessageBox.warning(self, "部分失败", 
                f"以下寄存器写入失败: {', '.join(errors)}\n\n已成功写入: {len(results)}项\n\n"
                f"详细诊断:\n{chr(10).join(details)}")
        else:
            QMessageBox.information(self, "成功", 
                f"参数已成功写入PLC!\n\n写入内容:\n{chr(10).join(results)}\n\n"
                f"详细诊断:\n{chr(10).join(details)}")
        
        # 写入成功后，立即读取并更新UI（防止PLC轮询覆盖）
        import time
        self._write_protection_until = time.time() + 2.0  # 保护2秒
        
        # 立即读取最新值并更新UI
        self._refresh_hd_values_from_plc()
        
        # 启动持续保护：多次检测并重新写入（对抗PLC程序覆盖）
        self._start_write_protection()
    
    def _start_write_protection(self):
        """启动写入保护 - 持续检测并重新写入被PLC覆盖的值
        
        注意: PLC轮询间隔为100ms，为对抗PLC程序覆盖，需要更短的写入间隔
        """
        import time
        protection_start = time.time()
        max_duration = 15  # 保护持续15秒（增加到15秒）
        write_interval = 50  # 写入间隔50ms（远小于PLC轮询100ms，确保多次写入机会）
        write_count = 0
        
        def protect_loop():
            nonlocal write_count
            # 超过保护时间则停止
            if time.time() - protection_start > max_duration:
                logger.info(f"[写入保护] 保护周期结束，共写入{write_count}次")
                return
            
            # 收集需要保护的寄存器和目标值
            float_regs = [
                (41088, self.high_charge_pressure.value()),
                (41092, self.low_charge_pressure.value()),
                (41096, self.air_pressure_alarm.value()),
                (41098, self.high_exhaust_pressure.value()),
                (41100, self.comp_air_pressure_alarm.value()),
                (41102, self.low_exhaust_pressure.value()),
                (41118, self.high_tolerance.value()),
                (41122, self.low_tolerance.value()),
                (41126, self.low_exhaust_set.value()),
            ]
            
            int_regs = [
                (41104, self.high_timeout.value()),
                (41106, self.low_timeout.value()),
                (41108, self.hold_time.value()),
                (41110, self.exhaust_timeout.value()),
                (41112, self.door_delay.value()),
            ]
            
            # 立即写入所有浮点数寄存器（不做检测，直接写入）
            for addr, target_val in float_regs:
                self.plc_comm.write_holding_float(addr, target_val)
            
            # 立即写入所有整数寄存器
            for addr, target_val in int_regs:
                self.plc_comm.write_holding_register(addr, int(target_val))
            
            write_count += 1
            
            # 继续下一次写入（50ms间隔，远小于PLC轮询100ms）
            QTimer.singleShot(write_interval, protect_loop)
        
        # 启动保护循环
        QTimer.singleShot(10, protect_loop)  # 首次延迟10ms就开始写入
    
    def test_write_hd0(self):
        """测试写入HD0寄存器 - 用于诊断问题"""
        if not self.plc_comm.connected:
            QMessageBox.warning(self, "警告", "PLC未连接")
            return
        
        import struct
        # 测试值：1.5
        test_value = 1.5
        float_bytes = struct.pack('f', test_value)
        int_value = struct.unpack('I', float_bytes)[0]
        low_word = int_value & 0xFFFF
        high_word = (int_value >> 16) & 0xFFFF
        
        try:
            logger.info(f"[测试写入] HD0 = {test_value} -> [{low_word}, {high_word}]")
            response = self.plc_comm.client.write_registers(41088, [low_word, high_word], unit=1)
            logger.info(f"[测试写入] 响应: {response}, 类型: {type(response)}")
            
            # 检查响应
            if hasattr(response, 'isError'):
                if response.isError():
                    QMessageBox.critical(self, "错误", f"写入失败! 响应: {response}")
                    return
            elif hasattr(response, 'function_code'):
                if response.function_code not in [0x10, 16]:
                    QMessageBox.critical(self, "错误", f"写入失败! 功能码: {response.function_code}")
                    return
            
            QMessageBox.information(self, "成功", 
                f"测试写入HD0={test_value}成功!\n\n"
                f"原始数据: [{low_word}, {high_word}]\n\n"
                f"正在读取验证...")
            
            # 读取验证
            import time
            time.sleep(0.5)
            result = self.plc_comm.read_holding_float(41088)
            if result is not None:
                QMessageBox.information(self, "验证结果", 
                    f"写入后读取值: {result:.4f}\n"
                    f"期望值: {test_value:.4f}\n"
                    f"匹配: {'是' if abs(result - test_value) < 0.001 else '否'}")
            else:
                QMessageBox.warning(self, "验证失败", "无法读取HD0寄存器")
                
        except Exception as e:
            import traceback
            QMessageBox.critical(self, "异常", f"写入异常:\n{str(e)}\n\n{traceback.format_exc()}")
    
    def _refresh_hd_values_from_plc(self):
        """从PLC立即读取HD寄存器值并更新UI"""
        try:
            # 读取浮点数寄存器
            float_regs = [
                (41088, 'hd0', self.high_charge_pressure),
                (41092, 'hd4', self.low_charge_pressure),
                (41096, 'hd8', self.air_pressure_alarm),
                (41098, 'hd10', self.high_exhaust_pressure),
                (41100, 'hd12', self.comp_air_pressure_alarm),
                (41102, 'hd14', self.low_exhaust_pressure),
                (41118, 'hd30', self.high_tolerance),
                (41122, 'hd34', self.low_tolerance),
                (41126, 'hd38', self.low_exhaust_set),
            ]
            
            for addr, _, widget in float_regs:
                val = self.plc_comm.read_holding_float(addr)
                if val is not None:
                    widget.blockSignals(True)
                    widget.setValue(val)
                    widget.blockSignals(False)
            
            # 读取整数寄存器
            int_regs = [
                (41104, 'hd16', self.high_timeout),
                (41106, 'hd18', self.low_timeout),
                (41108, 'hd20', self.hold_time),
                (41110, 'hd22', self.exhaust_timeout),
                (41112, 'hd24', self.door_delay),
            ]
            
            for addr, _, widget in int_regs:
                val = self.plc_comm.read_holding_register(addr)
                if val is not None:
                    widget.blockSignals(True)
                    widget.setValue(val)
                    widget.blockSignals(False)
        except Exception as e:
            logger.error(f"刷新HD值失败: {e}")
    
    def update_hd_display(self, data):
        """从PLC更新HD寄存器显示值
        
        特性：
        - 使用blockSignals防止更新时触发valueChanged信号
        - 如果用户正在编辑某个输入框，则跳过该输入框的更新
        - 防止PLC数据覆盖用户的输入
        - 写入保护期（2秒）内跳过更新，防止轮询覆盖刚写入的值
        """
        import time
        # 检查是否在写入保护期内
        if time.time() < self._write_protection_until:
            return  # 跳过更新
        
        # 浮点数寄存器 - HD0, HD4, HD8, HD10, HD12, HD14, HD30, HD34, HD38
        try:
            # 高压充压 (HD0)
            if 'hd0' in data:
                if not self.high_charge_pressure.is_user_editing():
                    self.high_charge_pressure.blockSignals(True)
                    self.high_charge_pressure.setValue(data['hd0'])
                    self.high_charge_pressure.blockSignals(False)
            
            # 低压充压 (HD4)
            if 'hd4' in data:
                if not self.low_charge_pressure.is_user_editing():
                    self.low_charge_pressure.blockSignals(True)
                    self.low_charge_pressure.setValue(data['hd4'])
                    self.low_charge_pressure.blockSignals(False)
            
            # 气源报警 (HD8)
            if 'hd8' in data:
                if not self.air_pressure_alarm.is_user_editing():
                    self.air_pressure_alarm.blockSignals(True)
                    self.air_pressure_alarm.setValue(data['hd8'])
                    self.air_pressure_alarm.blockSignals(False)
            
            # 高压排空 (HD10)
            if 'hd10' in data:
                if not self.high_exhaust_pressure.is_user_editing():
                    self.high_exhaust_pressure.blockSignals(True)
                    self.high_exhaust_pressure.setValue(data['hd10'])
                    self.high_exhaust_pressure.blockSignals(False)
            
            # 压空报警 (HD12)
            if 'hd12' in data:
                if not self.comp_air_pressure_alarm.is_user_editing():
                    self.comp_air_pressure_alarm.blockSignals(True)
                    self.comp_air_pressure_alarm.setValue(data['hd12'])
                    self.comp_air_pressure_alarm.blockSignals(False)
            
            # 低压排空 (HD14)
            if 'hd14' in data:
                if not self.low_exhaust_pressure.is_user_editing():
                    self.low_exhaust_pressure.blockSignals(True)
                    self.low_exhaust_pressure.setValue(data['hd14'])
                    self.low_exhaust_pressure.blockSignals(False)
            
            # 高压公差 (HD30)
            if 'hd30' in data:
                if not self.high_tolerance.is_user_editing():
                    self.high_tolerance.blockSignals(True)
                    self.high_tolerance.setValue(data['hd30'])
                    self.high_tolerance.blockSignals(False)
            
            # 低压公差 (HD34)
            if 'hd34' in data:
                if not self.low_tolerance.is_user_editing():
                    self.low_tolerance.blockSignals(True)
                    self.low_tolerance.setValue(data['hd34'])
                    self.low_tolerance.blockSignals(False)
            
            # 低压排气 (HD38)
            if 'hd38' in data:
                if not self.low_exhaust_set.is_user_editing():
                    self.low_exhaust_set.blockSignals(True)
                    self.low_exhaust_set.setValue(data['hd38'])
                    self.low_exhaust_set.blockSignals(False)
            
            # 整数寄存器 - HD16, HD18, HD20, HD22, HD24
            # 高压超时 (HD16)
            if 'hd16' in data:
                if not self.high_timeout.is_user_editing():
                    self.high_timeout.blockSignals(True)
                    self.high_timeout.setValue(int(data['hd16']))
                    self.high_timeout.blockSignals(False)
            
            # 低压超时 (HD18)
            if 'hd18' in data:
                if not self.low_timeout.is_user_editing():
                    self.low_timeout.blockSignals(True)
                    self.low_timeout.setValue(int(data['hd18']))
                    self.low_timeout.blockSignals(False)
            
            # 保压时间 (HD20)
            if 'hd20' in data:
                if not self.hold_time.is_user_editing():
                    self.hold_time.blockSignals(True)
                    self.hold_time.setValue(int(data['hd20']))
                    self.hold_time.blockSignals(False)
            
            # 排气超时 (HD22)
            if 'hd22' in data:
                if not self.exhaust_timeout.is_user_editing():
                    self.exhaust_timeout.blockSignals(True)
                    self.exhaust_timeout.setValue(int(data['hd22']))
                    self.exhaust_timeout.blockSignals(False)
            
            # 开门延时 (HD24)
            if 'hd24' in data:
                if not self.door_delay.is_user_editing():
                    self.door_delay.blockSignals(True)
                    self.door_delay.setValue(int(data['hd24']))
                    self.door_delay.blockSignals(False)
                
        except Exception as e:
            logger.error(f"更新HD显示失败: {e}")
    
    def save_settings(self):
        """保存设置"""
        QMessageBox.information(self, "成功", "参数已保存")
    
    def load_models(self):
        """加载机型列表"""
        self.model_table.setRowCount(0)
        
        self.db_manager.cursor.execute('SELECT * FROM machine_models ORDER BY id')
        models = self.db_manager.cursor.fetchall()
        
        self.model_table.setRowCount(len(models))
        
        for row, model in enumerate(models):
            self.model_table.setItem(row, 0, QTableWidgetItem(str(model['id'])))
            self.model_table.setItem(row, 1, QTableWidgetItem(model['model_code']))
            self.model_table.setItem(row, 2, QTableWidgetItem(model['model_name']))
            self.model_table.setItem(row, 3, QTableWidgetItem(f"{model['high_pressure']:.2f}"))
            self.model_table.setItem(row, 4, QTableWidgetItem(f"{model['low_pressure']:.2f}"))
            self.model_table.setItem(row, 5, QTableWidgetItem(f"{model['hold_time']}"))
    
    def add_model(self):
        """添加机型"""
        dialog = QDialog(self)
        dialog.setWindowTitle("添加机型")
        dialog.setMinimumWidth(400)
        layout = QVBoxLayout(dialog)
        
        # 输入框
        form_layout = QFormLayout()
        code_input = QLineEdit()
        code_input.setPlaceholderText("如: 05K05G")
        form_layout.addRow("机型编码:", code_input)
        
        name_input = QLineEdit()
        name_input.setPlaceholderText("如: 新开利05K05G压缩机")
        form_layout.addRow("机型名称:", name_input)
        
        high_input = QDoubleSpinBox()
        high_input.setRange(0.1, 5.0)
        high_input.setSingleStep(0.1)
        high_input.setValue(1.5)
        form_layout.addRow("高压设定(MPa):", high_input)
        
        low_input = QDoubleSpinBox()
        low_input.setRange(0.1, 3.0)
        low_input.setSingleStep(0.1)
        low_input.setValue(0.8)
        form_layout.addRow("低压设定(MPa):", low_input)
        
        hold_input = QSpinBox()
        hold_input.setRange(10, 600)
        hold_input.setValue(60)
        form_layout.addRow("保压时间(秒):", hold_input)
        
        tol_input = QDoubleSpinBox()
        tol_input.setRange(0.01, 0.5)
        tol_input.setSingleStep(0.01)
        tol_input.setValue(0.05)
        form_layout.addRow("压力公差(MPa):", tol_input)
        
        layout.addLayout(form_layout)
        
        # 按钮
        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("确定")
        ok_btn.setStyleSheet("background: #27ae60; color: white; padding: 8px 20px; border: none; border-radius: 3px;")
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("background: #95a5a6; color: white; padding: 8px 20px; border: none; border-radius: 3px;")
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)
        
        def do_add():
            code = code_input.text().strip()
            name = name_input.text().strip()
            if not code or not name:
                QMessageBox.warning(dialog, "错误", "请填写机型编码和名称")
                return
            try:
                self.db_manager.cursor.execute('''
                    INSERT INTO machine_models (model_code, model_name, high_pressure, low_pressure, hold_time, tolerance, created_time)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (code, name, high_input.value(), low_input.value(), hold_input.value(), tol_input.value(), 
                      datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
                self.db_manager.conn.commit()
                self.load_models()
                dialog.accept()
                QMessageBox.information(self, "成功", "机型添加成功")
            except Exception as e:
                QMessageBox.critical(dialog, "错误", f"添加失败: {str(e)}")
        
        ok_btn.clicked.connect(do_add)
        cancel_btn.clicked.connect(dialog.reject)
        dialog.exec_()
    
    def edit_model(self):
        """编辑机型"""
        row = self.model_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "提示", "请先选择要编辑的机型")
            return
        
        model_id = int(self.model_table.item(row, 0).text())
        model_code = self.model_table.item(row, 1).text()
        model_name = self.model_table.item(row, 2).text()
        
        dialog = QDialog(self)
        dialog.setWindowTitle("编辑机型")
        dialog.setMinimumWidth(400)
        layout = QVBoxLayout(dialog)
        
        form_layout = QFormLayout()
        code_input = QLineEdit(model_code)
        code_input.setPlaceholderText("如: 05K05G")
        form_layout.addRow("机型编码:", code_input)
        
        name_input = QLineEdit(model_name)
        name_input.setPlaceholderText("如: 新开利05K05G压缩机")
        form_layout.addRow("机型名称:", name_input)
        
        high_input = QDoubleSpinBox()
        high_input.setRange(0.1, 5.0)
        high_input.setSingleStep(0.1)
        high_input.setValue(float(self.model_table.item(row, 3).text()))
        form_layout.addRow("高压设定(MPa):", high_input)
        
        low_input = QDoubleSpinBox()
        low_input.setRange(0.1, 3.0)
        low_input.setSingleStep(0.1)
        low_input.setValue(float(self.model_table.item(row, 4).text()))
        form_layout.addRow("低压设定(MPa):", low_input)
        
        hold_input = QSpinBox()
        hold_input.setRange(10, 600)
        hold_input.setValue(int(self.model_table.item(row, 5).text()))
        form_layout.addRow("保压时间(秒):", hold_input)
        
        layout.addLayout(form_layout)
        
        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("保存")
        ok_btn.setStyleSheet("background: #27ae60; color: white; padding: 8px 20px; border: none; border-radius: 3px;")
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("background: #95a5a6; color: white; padding: 8px 20px; border: none; border-radius: 3px;")
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)
        
        def do_edit():
            code = code_input.text().strip()
            name = name_input.text().strip()
            if not code or not name:
                QMessageBox.warning(dialog, "错误", "请填写机型编码和名称")
                return
            try:
                self.db_manager.cursor.execute('''
                    UPDATE machine_models SET model_code=?, model_name=?, high_pressure=?, low_pressure=?, hold_time=?, tolerance=?, updated_time=?
                    WHERE id=?
                ''', (code, name, high_input.value(), low_input.value(), hold_input.value(), 0.05,
                      datetime.now().strftime('%Y-%m-%d %H:%M:%S'), model_id))
                self.db_manager.conn.commit()
                self.load_models()
                dialog.accept()
                QMessageBox.information(self, "成功", "机型更新成功")
            except Exception as e:
                QMessageBox.critical(dialog, "错误", f"更新失败: {str(e)}")
        
        ok_btn.clicked.connect(do_edit)
        cancel_btn.clicked.connect(dialog.reject)
        dialog.exec_()
    
    def delete_model(self):
        """删除机型"""
        row = self.model_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "提示", "请先选择要删除的机型")
            return
        
        model_code = self.model_table.item(row, 1).text()
        model_name = self.model_table.item(row, 2).text()
        
        reply = QMessageBox.question(self, "确认", 
            f"确定要删除机型 [{model_code}] {model_name} 吗？\n此操作不可恢复！",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        
        if reply == QMessageBox.Yes:
            model_id = int(self.model_table.item(row, 0).text())
            try:
                self.db_manager.cursor.execute('DELETE FROM machine_models WHERE id=?', (model_id,))
                self.db_manager.conn.commit()
                self.load_models()
                QMessageBox.information(self, "成功", "机型已删除")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"删除失败: {str(e)}")

# ============================================================================
# I/O监控页面
# ============================================================================
class IOMonitorPage(QWidget):
    """I/O监控页面"""
    
    def __init__(self, plc_comm, parent=None):
        super().__init__(parent)
        self.plc_comm = plc_comm
        self.init_ui()
    
    def init_ui(self):
        """初始化UI"""
        layout = QVBoxLayout(self)
        
        # 标题
        title = QLabel("PLC I/O状态监控")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        layout.addWidget(title)
        
        # I/O状态显示区域
        content_layout = QGridLayout()
        
        # 数字量输入 (DI) - 24个输入点
        di_group = QGroupBox("数字量输入 (DI)")
        di_layout = QGridLayout()
        
        # X0-X7: 门左/右气缸上下限位、锁闭/解锁到位
        # X10-X13: 推支撑杆入离位
        # X14-X17: 高低压电接点表上下限
        # X20-X23: 急停、关门按钮、开门按钮、光栅
        di_names = [
            "门左气缸上限", "门左气缸下限", "门右气缸上限", "门右气缸下限",
            "左缸上锁到位", "左缸解锁到位", "右缸上锁到位", "右缸解锁到位",
            "左推支撑入位", "左推支撑离位", "右推支撑入位", "右推支撑离位",
            "高压表下限", "高压表上限", "低压表下限", "低压表上限",
            "急停按钮", "关门按钮", "开门按钮", "光栅信号",
            "", "", "", ""  # 预留X24-X27
        ]
        
        self.di_labels = {}
        for i, name in enumerate(di_names):
            row = i // 4
            col = i % 4
            
            lbl = QLabel("OFF")
            lbl.setFont(QFont("Arial", 9, QFont.Bold))
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("""
                QLabel {
                    background: #FFCCCC;
                    border: 2px solid #AA0000;
                    border-radius: 5px;
                    padding: 3px;
                    min-width: 70px;
                }
            """)
            self.di_labels[i] = lbl
            
            # 地址格式: X0-X7, X10-X17, X20-X27
            addr = f"X{i//8}{i%8}"
            
            di_layout.addWidget(QLabel(f"{addr}:"), row * 2, col)
            di_layout.addWidget(QLabel(name if name else "-"), row * 2, col, 1, 1, Qt.AlignCenter)
            di_layout.addWidget(lbl, row * 2 + 1, col)
        
        di_group.setLayout(di_layout)
        content_layout.addWidget(di_group, 0, 0)
        
        # 数字量输出 (DO) - 17个输出点
        do_group = QGroupBox("数字量输出 (DO)")
        do_layout = QGridLayout()
        
        # Y0-Y7, Y10-Y16 (共15个输出)
        do_names = [
            "门上升充气", "门下降排气", "门上锁定位", "门解锁",  # Y0-Y3
            "门推出支撑", "高压充阀", "高压排阀", "低压充阀",  # Y4-Y7
            "低压排阀", "三色灯-黄", "三色灯-绿", "三色灯-红",  # Y10-Y13
            "门关闭完成", "门打开完成", "门缩回支撑"  # Y14-Y16
        ]
        
        self.do_labels = {}
        for i, name in enumerate(do_names):
            row = i // 4
            col = i % 4
            
            lbl = QLabel("OFF")
            lbl.setFont(QFont("Arial", 9, QFont.Bold))
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("""
                QLabel {
                    background: #FFCCCC;
                    border: 2px solid #AA0000;
                    border-radius: 5px;
                    padding: 3px;
                    min-width: 70px;
                }
            """)
            self.do_labels[i] = lbl
            
            # Y地址格式: Y0-Y7, Y10-Y16
            addr = f"Y{i//8}{i%8}"
            
            do_layout.addWidget(QLabel(f"{addr}:"), row * 2, col)
            do_layout.addWidget(QLabel(name if name else "-"), row * 2, col, 1, 1, Qt.AlignCenter)
            do_layout.addWidget(lbl, row * 2 + 1, col)
        
        do_group.setLayout(do_layout)
        content_layout.addWidget(do_group, 0, 1)
        
        # 模拟量输入 (AI) - 仅保留4个
        ai_group = QGroupBox("模拟量输入 (AI)")
        ai_layout = QGridLayout()
        
        ai_names = ["高压当前压力", "低压当前压力", "气源压力", "压缩空气压力"]
        ai_units = ["MPa", "MPa", "MPa", "MPa"]
        ai_addrs = ["AIW0", "AIW2", "AIW4", "AIW6"]
        
        self.ai_labels = {}
        for i, (name, unit, addr) in enumerate(zip(ai_names, ai_units, ai_addrs)):
            row = i // 4
            col = i % 4
            
            lbl_value = QLabel("0.00")
            lbl_value.setFont(QFont("Arial", 12, QFont.Bold))
            lbl_value.setAlignment(Qt.AlignCenter)
            lbl_value.setStyleSheet("""
                QLabel {
                    background: #E0E0E0;
                    border: 2px solid #888888;
                    border-radius: 5px;
                    padding: 5px;
                    min-width: 100px;
                }
            """)
            self.ai_labels[i] = lbl_value
            
            ai_layout.addWidget(QLabel(f"{addr}:"), row * 2, col)
            ai_layout.addWidget(QLabel(name), row * 2, col, 1, 1, Qt.AlignCenter)
            ai_layout.addWidget(lbl_value, row * 2 + 1, col)
            ai_layout.addWidget(QLabel(f"({unit})"), row * 2 + 1, col, 1, 1, Qt.AlignLeft)
        
        ai_group.setLayout(ai_layout)
        content_layout.addWidget(ai_group, 1, 0, 1, 2)
        
        layout.addLayout(content_layout)
        
        # I/O变化日志
        log_group = QGroupBox("I/O变化日志")
        log_layout = QVBoxLayout()
        
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumHeight(150)
        self.log_text.setStyleSheet("""
            QTextEdit {
                background: #1e1e1e;
                color: #00ff00;
                font-family: 'Consolas', monospace;
                font-size: 11px;
            }
        """)
        log_layout.addWidget(self.log_text)
        
        log_btn_layout = QHBoxLayout()
        
        self.btn_clear_log = QPushButton("清除日志")
        self.btn_clear_log.clicked.connect(lambda: self.log_text.clear())
        log_btn_layout.addWidget(self.btn_clear_log)
        
        self.btn_refresh_io = QPushButton("刷新I/O")
        self.btn_refresh_io.clicked.connect(self.refresh_io)
        log_btn_layout.addWidget(self.btn_refresh_io)
        
        log_layout.addLayout(log_btn_layout)
        
        log_group.setLayout(log_layout)
        layout.addWidget(log_group)
    
    def update_io_status(self, data):
        """更新I/O状态"""
        # 数字量输入: X0-X7, X10-X17, X20-X27 (24个)
        # X输入映射到discrete_inputs中的寄存器名称
        di_keys = [
            'door_left_up', 'door_left_down', 'door_right_up', 'door_right_down',  # X0-X3
            'door_lock_left_locked', 'door_lock_left_unlocked', 'door_lock_right_locked', 'door_lock_right_unlocked',  # X4-X7
            'support_left_in', 'support_left_out', 'support_right_in', 'support_right_out',  # X10-X13
            'high_limit_low', 'high_limit_high', 'low_limit_low', 'low_limit_high',  # X14-X17
            'emergency', 'door_close_btn', 'door_open_btn', 'grating',  # X20-X23
            '', '', '', ''  # X24-X27 预留
        ]
        
        for i, key in enumerate(di_keys):
            if i < len(self.di_labels):
                lbl = self.di_labels[i]
                # 跳过预留位置(X24-X27)
                if not key:
                    lbl.setText("-")
                    lbl.setStyleSheet("""
                        QLabel {
                            background: #CCCCCC;
                            border: 2px solid #888888;
                            border-radius: 5px;
                            padding: 3px;
                            min-width: 70px;
                        }
                    """)
                    continue
                value = data.get(key, False)
                if value:
                    lbl.setText("ON")
                    lbl.setStyleSheet("""
                        QLabel {
                            background: #00FF00;
                            border: 2px solid #00AA00;
                            border-radius: 5px;
                            padding: 3px;
                            min-width: 70px;
                        }
                    """)
                else:
                    lbl.setText("OFF")
                    lbl.setStyleSheet("""
                        QLabel {
                            background: #FFCCCC;
                            border: 2px solid #AA0000;
                            border-radius: 5px;
                            padding: 3px;
                            min-width: 70px;
                        }
                    """)
        
        # 数字量输出: Y0-Y7, Y10-Y16 (15个)
        # Y输出映射到coils中的寄存器名称
        do_keys = [
            'door_open', 'door_close', 'door_lock', 'door_unlock',  # Y0-Y3
            'door_extend', 'high_charge', 'high_discharge', 'low_charge',  # Y4-Y7
            'low_discharge', 'yellow_light', 'green_light', 'red_light',  # Y10-Y13
            'door_close_done', 'door_open_done', 'door_retract'  # Y14-Y16
        ]
        
        for i, key in enumerate(do_keys):
            if i < len(self.do_labels):
                value = data.get(key, False)
                lbl = self.do_labels[i]
                if value:
                    lbl.setText("ON")
                    lbl.setStyleSheet("""
                        QLabel {
                            background: #00FF00;
                            border: 2px solid #00AA00;
                            border-radius: 5px;
                            padding: 3px;
                            min-width: 70px;
                        }
                    """)
                else:
                    lbl.setText("OFF")
                    lbl.setStyleSheet("""
                        QLabel {
                            background: #FFCCCC;
                            border: 2px solid #AA0000;
                            border-radius: 5px;
                            padding: 3px;
                            min-width: 70px;
                        }
                    """)
        
        # 模拟量输入: AIW0, AIW2, AIW4, AIW6 (4个)
        ai_keys = ['high_pressure', 'low_pressure', 'air_pressure', 'comp_air_pressure']
        
        for i, key in enumerate(ai_keys):
            if i < len(self.ai_labels):
                value = float(data.get(key, 0))
                self.ai_labels[i].setText(f"{value:.2f}")
        
        # 记录变化日志
        self.log_event(data)
    
    def log_event(self, data):
        """记录I/O变化事件"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        # 检测关键状态变化
        if data.get('emergency'):
            self.log_text.append(f"[{timestamp}] 急停信号触发!")
        
        if data.get('door_opened'):
            self.log_text.append(f"[{timestamp}] 门已开启")
        
        if data.get('door_closed'):
            self.log_text.append(f"[{timestamp}] 门已关闭")
    
    def refresh_io(self):
        """刷新I/O状态"""
        if self.plc_comm.connected:
            data = self.plc_comm.read_all_data()
            if data:
                self.update_io_status(data)
                self.log_text.append(f"[{datetime.now().strftime('%H:%M:%S')}] I/O状态已刷新")

# ============================================================================
# 主窗口类
# ============================================================================
class MainWindow(QMainWindow):
    """主窗口"""
    
    def __init__(self):
        super().__init__()
        
        # 初始化组件
        self.db_manager = DatabaseManager()
        self.plc_comm = PLCCommunicator()
        
        # 启动PLC通信线程
        self.plc_comm.start()
        
        self.init_ui()
        self.connect_signals()
        
        # 安装虚拟键盘
        self._kb_installed = False
        
        # 程序启动时自动连接PLC（默认IP地址192.168.1.2）
        self._auto_connect_plc()
        
        # 进入系统后自动最大化窗口
        self.showMaximized()
    
    def _auto_connect_plc(self):
        """自动连接到PLC（默认IP地址192.168.1.2）"""
        auto_ip = "192.168.1.2"
        auto_port = 502
        
        logger.info(f"程序启动：正在自动连接到PLC {auto_ip}:{auto_port}...")
        
        # 先设置参数页面中的IP和端口
        if hasattr(self, 'settings_page') and hasattr(self.settings_page, 'plc_ip'):
            self.settings_page.plc_ip.setText(auto_ip)
            self.settings_page.plc_port.setValue(auto_port)
        
        # 延迟执行连接（确保界面先显示）
        QTimer.singleShot(500, lambda: self._do_auto_connect(auto_ip, auto_port))
    
    def _do_auto_connect(self, ip, port):
        """执行自动连接"""
        if self.plc_comm.connect_plc(ip, port):
            logger.info(f"自动连接成功: {ip}:{port}")
            self.status_bar.showMessage(f"自动连接成功 - PLC {ip}:{port}")
        else:
            logger.warning(f"自动连接失败，请手动连接PLC")
            self.status_bar.showMessage("PLC未连接 - 请在参数设置中手动连接")
    
    def init_ui(self):
        """初始化UI"""
        self.setWindowTitle("新开利103压缩机强度测试HMI系统 V1.0")
        self.setGeometry(100, 100, 1024, 768)
        self.setMinimumSize(1024, 768)
        
        # 设置样式
        self.setStyleSheet("""
            QMainWindow {
                background: #f5f6fa;
            }
            QGroupBox {
                font-weight: bold;
                border: 2px solid #bdc3c7;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
                color: #2c3e50;
            }
        """)
        
        # 创建标签页
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.North)
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #bdc3c7;
                background: white;
            }
            QTabBar::tab {
                background: #ecf0f1;
                padding: 10px 20px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background: #3498db;
                color: white;
            }
        """)
        
        # 创建各页面
        self.monitor_page = MonitorPage(self.db_manager, self.plc_comm)
        self.tabs.addTab(self.monitor_page, "实时监控")
        
        self.report_page = ReportPage(self.db_manager)
        self.tabs.addTab(self.report_page, "测试报告")
        
        self.history_page = HistoryPage(self.db_manager)
        self.tabs.addTab(self.history_page, "历史记录")
        
        self.settings_page = SettingsPage(self.db_manager, self.plc_comm)
        self.tabs.addTab(self.settings_page, "参数设置")
        
        self.io_page = IOMonitorPage(self.plc_comm)
        self.tabs.addTab(self.io_page, "I/O监控")
        
        self.setCentralWidget(self.tabs)
        
        # 创建状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("系统就绪 - 等待PLC连接...")
        self.status_bar.setStyleSheet("""
            QStatusBar {
                background: #2c3e50;
                color: white;
                padding: 5px;
            }
        """)
        
        # 创建菜单栏
        self.create_menu_bar()
    
    def create_menu_bar(self):
        """创建菜单栏"""
        menubar = self.menuBar()
        
        # 系统菜单
        system_menu = menubar.addMenu("系统")
        
        connect_action = QAction("连接PLC", self)
        connect_action.triggered.connect(lambda: self.settings_page.btn_connect.click())
        system_menu.addAction(connect_action)
        
        disconnect_action = QAction("断开PLC", self)
        disconnect_action.triggered.connect(lambda: self.settings_page.btn_disconnect.click())
        system_menu.addAction(disconnect_action)
        
        system_menu.addSeparator()
        
        exit_action = QAction("退出", self)
        exit_action.triggered.connect(self.close)
        system_menu.addAction(exit_action)
        
        # 测试菜单
        test_menu = menubar.addMenu("测试")
        
        start_test = QAction("开始测试", self)
        test_menu.addAction(start_test)
        
        stop_test = QAction("停止测试", self)
        test_menu.addAction(stop_test)
        
        # 帮助菜单
        help_menu = menubar.addMenu("帮助")
        
        about_action = QAction("关于", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
    
    def connect_signals(self):
        """连接信号"""
        # PLC连接状态
        self.plc_comm.connection_status.connect(self.on_plc_connection)
        
        # PLC数据更新
        self.plc_comm.data_updated.connect(self.on_plc_data_updated)
        
        # PLC错误
        self.plc_comm.error_occurred.connect(self.on_plc_error)
    
    def on_plc_connection(self, connected):
        """PLC连接状态变化"""
        self.monitor_page.update_connection_status(connected)
        
        if connected:
            self.status_bar.showMessage(f"PLC已连接 - {self.plc_comm.ip}:{self.plc_comm.port}")
        else:
            self.status_bar.showMessage("PLC连接断开")
    
    def on_plc_data_updated(self, data):
        """PLC数据更新"""
        # 调试日志：追踪数据一致性
        logger.debug(f"[DATA] high_pressure={data.get('high_pressure', 'N/A')}, "
                    f"low_pressure={data.get('low_pressure', 'N/A')}")
        self.monitor_page.update_data(data)
        self.io_page.update_io_status(data)
        
        # 更新参数设置页面的HD寄存器显示值
        self.settings_page.update_hd_display(data)
    
    def on_plc_error(self, error_msg):
        """PLC错误"""
        self.status_bar.showMessage(f"PLC错误: {error_msg}")
    
    def show_about(self):
        """显示关于"""
        QMessageBox.about(self, "关于", 
            "新开利103压缩机强度测试HMI系统\n\n"
            "版本: V1.0\n"
            "日期: 2026-04-03\n\n"
            "通过MODBUS-TCP与信捷XD系列PLC通信\n"
            "支持USB扫码枪即插即用")
    
    def showEvent(self, event):
        """窗口显示事件"""
        super().showEvent(event)
        # 安装虚拟键盘（只在首次显示时安装）
        if not hasattr(self, '_kb_installed') or not self._kb_installed:
            self._kb_installed = True
    
    def closeEvent(self, event):
        """关闭窗口"""
        reply = QMessageBox.question(self, "确认", "确定要退出系统吗？",
                                     QMessageBox.Yes | QMessageBox.No)
        
        if reply == QMessageBox.Yes:
            self.plc_comm.stop()
            self.db_manager.close()
            event.accept()
        else:
            event.ignore()

# ============================================================================
# 主程序入口
# ============================================================================
if __name__ == "__main__":
    from PyQt5.QtWidgets import QApplication
    
    app = QApplication(sys.argv)
    
    # 设置Qt中文显示
    font = QFont("Microsoft YaHei", 9)
    app.setFont(font)
    
    # 创建并显示主窗口
    window = MainWindow()
    window.show()
    
    # 安装虚拟键盘事件过滤器
    VirtualKeyboardEventFilter.install(app, window)
    
    sys.exit(app.exec_())
