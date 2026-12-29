import React, { useRef, useEffect, useState } from 'react';
import * as echarts from 'echarts/core';
import { MapChart } from 'echarts/charts';
import { GeoComponent, TooltipComponent, VisualMapContinuousComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { Search } from 'lucide-react';
import { fetchChinaGeoJSON, provinceNameMap } from '../data/chinaGeoJSON';
import { groupService } from '../services/groupService';

echarts.use([MapChart, GeoComponent, TooltipComponent, VisualMapContinuousComponent, CanvasRenderer]);

interface ClubData {
  [province: string]: {
    count: number;
  };
}

interface ChinaMapModuleProps {
  className?: string;
  onProvinceSelect?: (province: string) => void;
}

const ChinaMapModule: React.FC<ChinaMapModuleProps> = ({ className = '', onProvinceSelect }) => {
  const onProvinceSelectRef = useRef(onProvinceSelect);
  onProvinceSelectRef.current = onProvinceSelect;
  const mapRef = useRef<HTMLDivElement>(null);
  const [retry, setRetry] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [clubData, setClubData] = useState<ClubData>({});
  const [error, setError] = useState<string | null>(null);

  // 获取省份统计数据
  useEffect(() => {
    let active = true;
    const fetchProvinceData = async () => {
      try {
        setIsLoading(true);
        const response = await groupService.getProvinceStats();

        // 转换数据格式
        const transformedData: ClubData = {};

        for (const stat of response.province_stats) {
          if (stat.province) {
            transformedData[stat.province] = {
              count: stat.count,
            };
          }
        }

        if (active) setClubData(transformedData);
      } catch (err) {
        if (!active) return;
        console.error('获取省份数据失败:', err);
        setError('获取数据失败，请稍后重试');
      } finally {
        if (active) setIsLoading(false);
      }
    };

    fetchProvinceData();
    return () => { active = false; };
  }, [retry]);

  useEffect(() => {
    const container = mapRef.current;
    if (!container || isLoading || error) return;
    let active = true;
    let chart: ReturnType<typeof echarts.init> | undefined;
    const resize = () => chart?.resize();

    const initMap = async () => {
      try {
        const geoData = await fetchChinaGeoJSON();
        if (!active) return;
        chart = echarts.init(container);

        // 注册中国地图
        echarts.registerMap('china', geoData);

        const provinceData = Object.entries(clubData).map(([province, data]) => ({
          name: province, // API返回的已经是完整省份名称，直接使用
          value: data.count,
        }));
        const maxValue = Math.max(...provinceData.map(item => item.value), 1);

        const option = {
          tooltip: {
            trigger: 'item',
            formatter: function (params: any) {
              if (params.data) {
                return `
                  <div style="padding: 12px; background: #000; color: #fff; border: 2px solid #d90614; font-family: sans-serif;">
                    <div style="font-weight: 900; margin-bottom: 4px; color: #d90614; font-size: 16px; border-bottom: 1px solid #d90614;">${echarts.format.encodeHTML(params.data.name)}</div>
                    <div style="font-weight: bold;">社团数量: ${Number(params.data.value)}个</div>
                    <div style="color: #999; font-size: 10px; margin-top: 4px;">点击查看详情</div>
                  </div>
                `;
              }
              return `<div style="padding: 8px; background: #000; color: #fff;">${echarts.format.encodeHTML(params.name)}<br/>暂无社团数据</div>`;
            },
            backgroundColor: 'transparent',
            borderColor: 'transparent',
            borderWidth: 0,
            padding: 0
          },
          visualMap: {
            type: 'continuous',
            left: '5%',
            bottom: '10%',
            min: 0,
            max: maxValue,
            text: ['高', '低'],
            realtime: false,
            calculable: true,
            inRange: {
              color: ['#ffffff', '#ffccd2', '#ff808f', '#ff334d', '#d90614']
            },
            textStyle: {
              color: '#000',
              fontWeight: 'bold'
            }
          },
          series: [
            {
              name: '社团数量',
              type: 'map',
              map: 'china',
              roam: true,
              zoom: 1.2,
              scaleLimit: {
                min: 0.8,
                max: 3
              },
              emphasis: {
                label: {
                  show: true,
                  color: '#fff',
                  fontWeight: 'bold'
                },
                itemStyle: {
                  areaColor: '#000',
                  borderColor: '#d90614',
                  borderWidth: 2
                }
              },
              select: {
                label: {
                  show: true,
                  color: '#fff',
                  fontWeight: 'bold'
                },
                itemStyle: {
                  areaColor: '#d90614',
                  borderColor: '#000',
                  borderWidth: 2
                }
              },
              itemStyle: {
                borderColor: '#000',
                borderWidth: 1,
                areaColor: '#fff'
              },
              data: provinceData
            }
          ]
        };

        chart.setOption(option);

        // 添加点击事件监听
        chart.on('click', function (params: any) {
          const provinceName = params.name;
          const data = Object.entries(clubData).find(([key]) =>
            provinceNameMap[key] === provinceName || key === provinceName
          );
          if (data) {
            // 通知父组件省份被选中
            onProvinceSelectRef.current?.(data[0]);
          } else {
            // 通知父组件省份被选中（无数据）
            onProvinceSelectRef.current?.(provinceName);
          }
        });

        window.addEventListener('resize', resize);
      } catch (error) {
        if (!active) return;
        console.error('地图初始化失败:', error);
        setError('地图初始化失败');
      }
    };

    initMap();
    return () => {
      active = false;
      window.removeEventListener('resize', resize);
      chart?.dispose();
    };
  }, [clubData, isLoading, error]);

  if (error) {
    return (
      <div className={`bg-white rounded-lg shadow-lg p-6 ${className}`}>
        <div className="text-center py-8">
          <p className="text-red-600 mb-4">{error}</p>
          <button
            onClick={() => {
              setError(null);
              setIsLoading(true);
              setRetry(count => count + 1);
            }}
            className="px-4 py-2 bg-p5-red text-white border-2 border-black hover:bg-black"
          >
            重新加载
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className={`relative group ${className}`}>

      <div className="relative z-10 bg-white overflow-hidden">
        {/* 背景装饰 */}
        <div className="absolute top-0 right-0 w-64 h-64 p5-halftone opacity-5 -rotate-45 translate-x-32 -translate-y-32"></div>

        <div className="relative">
          {isLoading && (
            <div className="absolute inset-0 flex items-center justify-center bg-gray-50/80 backdrop-blur-sm z-20">
              <div className="text-center">
                <div className="w-12 h-12 border-4 border-p5-red border-t-black rounded-full animate-spin mx-auto mb-4"></div>
                <div className="text-lg font-black">正在同步数据...</div>
              </div>
            </div>
          )}
          <div
            aria-label="全国社团分布地图"
            ref={mapRef}
            className="w-full h-96 lg:h-[550px] bg-white border-2 border-black"
            style={{ minHeight: '400px' }}
          />
        </div>

        {/* 地图说明 & 统计 */}
        <div className="mt-8 grid grid-cols-1 md:grid-cols-3 gap-6">
          <div className="md:col-span-1 space-y-4">
            <div className="bg-black text-white p-4 border-2 border-p5-red shadow-[4px_4px_0_0_black]">
              <div className="flex items-center gap-3 mb-2">
                <Search className="w-5 h-5 text-p5-red" />
                <span className="font-black text-xs">使用说明</span>
              </div>
              <ul className="text-xs font-bold space-y-1 text-gray-300">
                <li>• 点击省份查看社团详情</li>
                <li>• 支持缩放与拖拽</li>
              </ul>
            </div>
          </div>

          <div className="md:col-span-2 grid grid-cols-2 gap-4">
            <div className="relative group/stat">
              <div className="absolute inset-0 bg-p5-red translate-x-1 translate-y-1 z-0"></div>
              <div className="relative z-10 bg-black p-4 border-2 border-white flex flex-col items-center justify-center">
                <div className="text-3xl font-black text-white" style={{ textShadow: '2px 2px 0px #d90614' }}>
                  {Object.keys(clubData).length}
                </div>
                <div className="text-[10px] font-black text-p5-red">覆盖省份</div>
              </div>
            </div>
            <div className="relative group/stat">
              <div className="absolute inset-0 bg-white translate-x-1 translate-y-1 z-0"></div>
              <div className="relative z-10 bg-black p-4 border-2 border-p5-red flex flex-col items-center justify-center">
                <div className="text-3xl font-black text-white" style={{ textShadow: '2px 2px 0px #d90614' }}>
                  {Object.values(clubData).reduce((sum, data) => sum + data.count, 0)}
                </div>
                <div className="text-[10px] font-black text-gray-400">社团总数</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ChinaMapModule;
