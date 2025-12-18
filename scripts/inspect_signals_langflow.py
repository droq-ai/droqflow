# Script optimized for Langflow Python Interpreter component
# All functions defined inside inspect_signals() for closure scope access
import json
import re
import statistics
import os
from qdrant_client import QdrantClient
from lfx.schema.data import Data

COLLECTION_NAME = "signals"
NEWS_COLLECTION_NAME = "news"
QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", 6333))

def inspect_signals():
    """Main function - all helper functions defined inside for closure scope"""
    
    # Import QdrantClient inside function (for Langflow closure access)
    from qdrant_client import QdrantClient as qdrant_client_class
    
    # Capture module-level constants at function start
    qdrant_host = os.getenv("QDRANT_HOST", "qdrant")
    qdrant_port = int(os.getenv("QDRANT_PORT", 6333))
    collection_name = "signals"
    news_collection_name = "news"
    
    # Define all helper functions inside inspect_signals() for closure access
    def get_qdrant_client():
        """Get Qdrant client instance"""
        # QdrantClient is lazy - it doesn't connect until first use
        # Use host/port format (most compatible)
        try:
            client = qdrant_client_class(host=qdrant_host, port=qdrant_port)
            return client
        except Exception as e:
            error_msg = str(e)
            # If that fails, try URL format
            try:
                qdrant_url = "http://%s:%d" % (qdrant_host, qdrant_port)
                client = qdrant_client_class(url=qdrant_url)
                return client
            except Exception as e2:
                # Store error for debugging
                error_msg = "%s | %s" % (error_msg, str(e2))
                return None
    
    def get_collection_info(collection_name):
        """Get collection information including vector size"""
        client = get_qdrant_client()
        if not client:
            return None
        try:
            collection_info = client.get_collection(collection_name)
            return collection_info
        except Exception as e:
            return None
    
    def extract_news_data_from_point(news_point):
        """Extract news data from a Qdrant point (can be dict or PointStruct)"""
        if hasattr(news_point, 'payload'):
            payload = news_point.payload or {}
            point_id = news_point.id
        elif isinstance(news_point, dict):
            payload = news_point.get('payload', {})
            point_id = news_point.get('id')
        else:
            payload = {}
            point_id = None
        
        page_content = payload.get('page_content', '') if payload else ''
        metadata = payload.get('metadata', {}) if payload else {}
        
        title = None
        summary = None
        timestamp = None
        source = None
        
        try:
            if isinstance(page_content, str):
                try:
                    parsed = json.loads(page_content)
                    if isinstance(parsed, dict):
                        title = parsed.get('title') or parsed.get('headline')
                        summary = parsed.get('summary') or parsed.get('description') or parsed.get('text')
                        timestamp = parsed.get('timestamp') or parsed.get('date') or parsed.get('published')
                        source = parsed.get('source') or parsed.get('url')
                except:
                    try:
                        import ast
                        parsed = ast.literal_eval(page_content)
                        if isinstance(parsed, dict):
                            title = parsed.get('title') or parsed.get('headline')
                            summary = parsed.get('summary') or parsed.get('description') or parsed.get('text')
                            timestamp = parsed.get('timestamp') or parsed.get('date') or parsed.get('published')
                            source = parsed.get('source') or parsed.get('url')
                    except:
                        pass
            
            if not title:
                title = metadata.get('title') or metadata.get('headline')
            if not summary:
                summary = metadata.get('summary') or metadata.get('description') or metadata.get('text')
            if not timestamp:
                timestamp = metadata.get('timestamp') or metadata.get('date') or metadata.get('published')
            if not source:
                source = metadata.get('source') or metadata.get('url')
            
            if not summary and isinstance(page_content, str) and len(page_content) > 20:
                summary = page_content[:500]
        except Exception:
            pass
        
        return {
            'title': title or 'Untitled',
            'summary': summary or '',
            'timestamp': timestamp,
            'source': source,
            'point_id': point_id
        }
    
    def fetch_all_news_fallback(limit=50):
        """Fallback: Fetch all news points when vector search is not available"""
        client = get_qdrant_client()
        if not client:
            return []
        
        all_news = []
        offset = None
        
        try:
            while True:
                result, next_offset = client.scroll(
                    collection_name=news_collection_name,
                    limit=100,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False
                )
                
                if not result:
                    break
                
                for point in result:
                    all_news.append({
                        'id': point.id,
                        'payload': point.payload or {}
                    })
                
                if len(all_news) >= limit:
                    break
                
                if next_offset is None:
                    break
                offset = next_offset
        except Exception as e:
            pass
        
        return all_news[:limit]
    
    def fetch_relevant_news_using_qdrant_search(limit=50):
        """Fetch relevant news using Qdrant vector similarity search"""
        client = get_qdrant_client()
        if not client:
            return []
        
        try:
            collections = client.get_collections()
            collection_names = [c.name for c in collections.collections]
            if news_collection_name not in collection_names:
                return []
        except Exception:
            return []
        
        collection_info = get_collection_info(news_collection_name)
        if not collection_info:
            return []
        
        all_news = fetch_all_news_fallback(limit * 2)
        
        relevant_keywords = [
            'bitcoin', 'btc', 'crypto', 'cryptocurrency', 'trading', 'market',
            'price', 'bullish', 'bearish', 'ethereum', 'blockchain', 'exchange',
            'binance', 'coinbase', 'investment', 'whale', 'halving', 'etf'
        ]
        
        scored_news = []
        for news_point in all_news:
            news_data = extract_news_data_from_point(news_point)
            title = (news_data.get('title') or '').lower()
            summary = (news_data.get('summary') or '').lower()
            text = "%s %s" % (title, summary)
            
            relevance_score = sum(2 if keyword in title else 1 for keyword in relevant_keywords if keyword in text)
            
            if relevance_score > 0:
                scored_news.append({
                    'point': news_point,
                    'relevance_score': relevance_score,
                    'news_data': news_data
                })
        
        scored_news.sort(key=lambda x: x['relevance_score'], reverse=True)
        return [item['point'] for item in scored_news[:limit]]
    
    def correlate_news_with_price_movements(news_list, price_data_with_time):
        """Correlate news with BTC price movements to find most impactful news"""
        from datetime import datetime, timedelta
        
        def parse_news_timestamp(ts_str):
            """Parse news timestamp to datetime"""
            if not ts_str:
                return None
            try:
                formats = [
                    "%a, %d %b %Y %H:%M:%S %Z",
                    "%a, %d %b %Y %H:%M:%S GMT",
                    "%Y-%m-%d %H:%M:%S",
                    "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%dT%H:%M:%SZ",
                    "%Y-%m-%dT%H:%M:%S.%fZ",
                ]
                for fmt in formats:
                    try:
                        return datetime.strptime(str(ts_str), fmt)
                    except:
                        continue
                try:
                    return datetime.fromisoformat(str(ts_str).replace('Z', '+00:00'))
                except:
                    pass
            except:
                pass
            return None
        
        if not price_data_with_time or len(price_data_with_time) < 2:
            return []
        
        price_times = [t for t, _ in price_data_with_time]
        min_price_time = min(price_times)
        max_price_time = max(price_times)
        
        news_window_start = min_price_time - timedelta(minutes=30)
        news_window_end = max_price_time + timedelta(hours=2)
        
        news_with_time = []
        news_without_time = []
        for news in news_list:
            news_data = extract_news_data_from_point(news)
            news_time = parse_news_timestamp(news_data['timestamp'])
            if news_time:
                if news_window_start <= news_time <= news_window_end:
                    news_with_time.append((news_time, news_data))
                else:
                    news_without_time.append((news_time, news_data))
            else:
                news_without_time.append((None, news_data))
        
        if not news_with_time and news_without_time:
            news_with_time = news_without_time[:10]
        
        if not news_with_time:
            return []
        
        from datetime import datetime
        news_with_time.sort(key=lambda x: x[0] if x[0] is not None else datetime.min)
        impactful_news = []
        
        for news_time, news_data in news_with_time:
            if news_time is None:
                continue
                
            price_movements = []
            for price_time, price_item in price_data_with_time:
                time_diff = (price_time - news_time).total_seconds()
                if 0 <= time_diff <= 7200:
                    price_movements.append((price_time, price_item))
                elif -1800 <= time_diff < 0:
                    price_movements.append((price_time, price_item))
            
            if not price_movements:
                continue
            
            price_movements.sort(key=lambda x: x[0])
            
            if len(price_movements) >= 2:
                first_price = price_movements[0][1]['price']
                last_price = price_movements[-1][1]['price']
                price_change_pct = ((last_price - first_price) / first_price) * 100
                
                prices = [p[1]['price'] for p in price_movements]
                if len(prices) > 1:
                    price_changes = [(prices[i] - prices[i-1]) / prices[i-1] * 100 
                                   for i in range(1, len(prices))]
                    volatility = statistics.stdev(price_changes) if len(price_changes) > 1 else 0
                else:
                    volatility = 0
                
                impact_score = abs(price_change_pct) + (volatility * 3)
                
                if impact_score > 0.001:
                    impactful_news.append({
                        'news': news_data,
                        'news_time': news_time,
                        'price_change_pct': price_change_pct,
                        'volatility': volatility,
                        'impact_score': impact_score,
                        'num_price_points': len(price_movements)
                    })
        
        if not impactful_news and news_with_time:
            for news_time, news_data in news_with_time[:5]:
                if news_time is None:
                    impactful_news.append({
                        'news': news_data,
                        'news_time': None,
                        'price_change_pct': 0.0,
                        'volatility': 0.0,
                        'impact_score': 0.3,
                        'num_price_points': 0,
                        'note': 'News found but timestamp not available'
                    })
                else:
                    closest_price = None
                    min_time_diff = float('inf')
                    for price_time, price_item in price_data_with_time:
                        time_diff = abs((price_time - news_time).total_seconds())
                        if time_diff < min_time_diff:
                            min_time_diff = time_diff
                            closest_price = price_item
                    
                    if closest_price and min_time_diff < 86400:
                        impactful_news.append({
                            'news': news_data,
                            'news_time': news_time,
                            'price_change_pct': 0.0,
                            'volatility': 0.0,
                            'impact_score': 0.5,
                            'num_price_points': 1,
                            'note': 'News found but time correlation uncertain (closest signal: %.1fh away)' % (min_time_diff/3600)
                        })
        
        impactful_news.sort(key=lambda x: x['impact_score'], reverse=True)
        return impactful_news[:5]
    
    def format_news_for_display(news_item):
        """Format news item for display - extract title, summary, and timestamp from summary field"""
        news = news_item.get('news', {})
        news_time = news_item.get('news_time')
        
        title = None
        summary = None
        timestamp = None
        
        title = news.get('title')
        summary = news.get('summary')
        timestamp = news.get('timestamp')
        
        if summary:
            summary_str = str(summary).strip()
            
            if summary_str.endswith('...'):
                for end_char in [']', '}']:
                    last_pos = summary_str.rfind(end_char, 0, -3)
                    if last_pos > 0:
                        summary_str = summary_str[:last_pos + 1]
                        break
            
            if summary_str.startswith('[') or summary_str.startswith('{'):
                try:
                    import ast
                    parsed = ast.literal_eval(summary_str)
                    if isinstance(parsed, list) and len(parsed) > 0:
                        first_item = parsed[0]
                        if isinstance(first_item, dict):
                            if not title or title == 'Untitled':
                                title = first_item.get('title') or first_item.get('headline')
                            if not timestamp:
                                timestamp = first_item.get('published') or first_item.get('timestamp') or first_item.get('date')
                            actual_summary = first_item.get('summary') or first_item.get('description') or first_item.get('text')
                            if actual_summary:
                                summary = actual_summary
                    elif isinstance(parsed, dict):
                        if not title or title == 'Untitled':
                            title = parsed.get('title') or parsed.get('headline')
                        if not timestamp:
                            timestamp = parsed.get('published') or parsed.get('timestamp') or parsed.get('date')
                        actual_summary = parsed.get('summary') or parsed.get('description') or parsed.get('text')
                        if actual_summary:
                            summary = actual_summary
                except:
                    try:
                        import json
                        parsed = json.loads(summary_str)
                        if isinstance(parsed, list) and len(parsed) > 0:
                            first_item = parsed[0]
                            if isinstance(first_item, dict):
                                if not title or title == 'Untitled':
                                    title = first_item.get('title') or first_item.get('headline')
                                if not timestamp:
                                    timestamp = first_item.get('published') or first_item.get('timestamp') or first_item.get('date')
                                actual_summary = first_item.get('summary') or first_item.get('description') or first_item.get('text')
                                if actual_summary:
                                    summary = actual_summary
                        elif isinstance(parsed, dict):
                            if not title or title == 'Untitled':
                                title = parsed.get('title') or parsed.get('headline')
                            if not timestamp:
                                timestamp = parsed.get('published') or parsed.get('timestamp') or parsed.get('date')
                            actual_summary = parsed.get('summary') or parsed.get('description') or parsed.get('text')
                            if actual_summary:
                                summary = actual_summary
                    except:
                        pass
        
        if news_time:
            timestamp = news_time
        
        return {
            'title': title,
            'summary': summary or '',
            'timestamp': timestamp
        }
    
    def generate_llm_feedback_report(price_data_with_time, buy_signals, sell_signals, wait_signals, signal_counts, impactful_news=None):
        """Generate a concise feedback report for LLM agent to improve predictions"""
        
        # Define newline character to avoid quote issues when code is embedded
        nl = chr(10)
        
        buy_total = len(buy_signals)
        buy_correct = sum(1 for s in buy_signals if s['correct']) if buy_signals else 0
        buy_hit_rate = (buy_correct / buy_total * 100) if buy_total > 0 else 0
        avg_buy_change = sum(s['price_change_pct'] for s in buy_signals) / buy_total if buy_total > 0 else 0
        
        sell_total = len(sell_signals)
        sell_correct = sum(1 for s in sell_signals if s['correct']) if sell_signals else 0
        sell_hit_rate = (sell_correct / sell_total * 100) if sell_total > 0 else 0
        
        wait_total = len(wait_signals)
        wait_correct = sum(1 for s in wait_signals if s['correct']) if wait_signals else 0
        wait_hit_rate = (wait_correct / wait_total * 100) if wait_total > 0 else 0
        
        all_trade_signals = buy_signals + sell_signals
        overall_trade_hit_rate = (sum(1 for s in all_trade_signals if s['correct']) / len(all_trade_signals) * 100) if all_trade_signals else 0
        
        signal_groups = {
            'BUY': [],
            'SELL': [],
            'WAIT': [],
            'STRONG_BUY': [],
            'STRONG_SELL': []
        }
        
        for i in range(len(price_data_with_time) - 1):
            current_time, current_item = price_data_with_time[i]
            next_time, next_item = price_data_with_time[i + 1]
            
            signal = current_item.get('signal')
            if not signal or signal not in signal_groups:
                continue
                
            current_price = current_item['price']
            next_price = next_item['price']
            price_change_pct = ((next_price - current_price) / current_price) * 100
            
            signal_groups[signal].append({
                'price_change_pct': price_change_pct,
                'confidence': current_item.get('confidence')
            })
        
        # Build feedback report using list and join to avoid quote issues
        total_signal_count = sum(signal_counts.values())
        report_lines = []
        report_lines.append('## Historical Performance Feedback (Last 30 Minutes - %d Signals)' % total_signal_count)
        report_lines.append('')
        report_lines.append('### Performance Summary:')
        report_lines.append('- **Overall Trading Accuracy (BUY+SELL): %.1f%%**' % overall_trade_hit_rate)
        report_lines.append('- **BUY Signals: %d total, %d correct (%.1f%% hit rate)**' % (buy_total, buy_correct, buy_hit_rate))
        report_lines.append('- **SELL Signals: %d total, %d correct (%.1f%% hit rate)**' % (sell_total, sell_correct, sell_hit_rate))
        report_lines.append('- **WAIT Signals: %d total, %d correct (%.1f%% hit rate)**' % (wait_total, wait_correct, wait_hit_rate))
        report_lines.append('')
        report_lines.append('### Critical Issues Identified:')
        
        if buy_total > 0 and buy_hit_rate < 50:
            avg_buy_change_val = statistics.mean([s['price_change_pct'] for s in buy_signals]) if buy_signals else 0
            report_lines.append('- **BUY signals are UNDERPERFORMING**: Only %.1f%% accuracy' % buy_hit_rate)
            report_lines.append('  - Average price change after BUY signals: %.4f%% (expected positive)' % avg_buy_change_val)
            if avg_buy_change_val < 0:
                report_lines.append('  - ⚠️ BUY signals are actually leading to NEGATIVE price changes on average')
            report_lines.append('  - Recommendation: Be MUCH more conservative with BUY signals')
            report_lines.append('  - Only recommend BUY when confidence > 0.85 and strong bullish indicators present')
        
        if sell_total > 0 and sell_hit_rate < 50:
            avg_sell_change_val = statistics.mean([s['price_change_pct'] for s in sell_signals]) if sell_signals else 0
            strong_sell_count = sum(1 for s in sell_signals if s.get('signal_type') == 'STRONG_SELL')
            signal_label = 'SELL/STRONG_SELL' if strong_sell_count > 0 else 'SELL'
            
            report_lines.append('- **%s signals: %.1f%% accuracy**' % (signal_label, sell_hit_rate))
            report_lines.append('  - Average price change: %.4f%% (expected negative)' % avg_sell_change_val)
            if avg_sell_change_val > 0:
                report_lines.append('  - ⚠️ CRITICAL: %s signals are actually leading to POSITIVE price changes on average' % signal_label)
        
        if wait_total > 0:
            avg_wait_change_val = statistics.mean([s['price_change_pct'] for s in wait_signals]) if wait_signals else 0
            if wait_hit_rate > 80:
                report_lines.append('- **WAIT signals are performing WELL**: %.1f%% accuracy' % wait_hit_rate)
                report_lines.append('  - This suggests your cautious approach is working')
                report_lines.append('  - Continue using WAIT when market conditions are uncertain')
        
        report_lines.append('')
        report_lines.append('### Statistical Analysis by Signal Type:')
        
        for signal_type, changes in signal_groups.items():
            if not changes:
                continue
            
            price_changes_pct = [c['price_change_pct'] for c in changes]
            mean_change = statistics.mean(price_changes_pct)
            positive_pct = sum(1 for pct in price_changes_pct if pct > 0) / len(price_changes_pct) * 100
            negative_pct = sum(1 for pct in price_changes_pct if pct < 0) / len(price_changes_pct) * 100
            
            report_lines.append('')
            report_lines.append('**%s** (%d signals):' % (signal_type, len(changes)))
            report_lines.append('- Mean price change: %.4f%%' % mean_change)
            
            if signal_type in ['BUY', 'STRONG_BUY']:
                if mean_change < 0:
                    report_lines.append('- ⚠️ CRITICAL: %s signals result in NEGATIVE price changes on average' % signal_type)
                    report_lines.append('- Only %.1f%% of %s signals led to price increases' % (positive_pct, signal_type))
                else:
                    report_lines.append('- ✓ %.1f%% of signals led to price increases' % positive_pct)
            elif signal_type in ['SELL', 'STRONG_SELL']:
                if mean_change > 0:
                    report_lines.append('- ⚠️ CRITICAL: %s signals result in POSITIVE price changes on average' % signal_type)
                    report_lines.append('- Only %.1f%% of %s signals led to price decreases' % (negative_pct, signal_type))
                else:
                    report_lines.append('- ✓ %.1f%% of signals led to price decreases' % negative_pct)
            else:
                if abs(mean_change) < 0.1:
                    report_lines.append('- ✓ WAIT signals correctly predict minimal price movement')
                else:
                    report_lines.append('- Price movement after WAIT: %.4f%% (should be ~0%%)' % mean_change)
        
        report_lines.append('')
        report_lines.append('### Actionable Recommendations for Next Analysis:')
        
        if buy_total > 0 and buy_hit_rate < 30:
            report_lines.append('1. **URGENT**: BUY signals have only %.1f%% accuracy - this is CRITICAL' % buy_hit_rate)
            report_lines.append('   - Increase confidence threshold for BUY to >0.85')
            report_lines.append('   - Require multiple strong bullish indicators before recommending BUY')
            report_lines.append('   - Consider using WAIT more often instead of BUY when uncertain')
        
        if wait_total > buy_total:
            report_lines.append('2. You are using WAIT (%d) more than BUY (%d) - this is good given current performance' % (wait_total, buy_total))
            report_lines.append('   - Continue being conservative')
            report_lines.append('   - WAIT accuracy is %.1f%% - trust your cautious instincts' % wait_hit_rate)
        
        if overall_trade_hit_rate < 30:
            report_lines.append('3. **Overall trading accuracy is LOW (%.1f%%)**' % overall_trade_hit_rate)
            report_lines.append('   - Focus on improving signal quality over quantity')
            report_lines.append('   - Analyze what made the %d successful signals different' % (buy_correct + sell_correct))
            report_lines.append('   - Look for patterns in successful vs failed predictions')
        
        total_signals = sum(signal_counts.values())
        report_lines.append('')
        report_lines.append('### Signal Distribution (Last 30 Minutes):')
        for sig, count in sorted(signal_counts.items(), key=lambda x: x[1], reverse=True):
            pct = (count / total_signals * 100) if total_signals > 0 else 0
            report_lines.append('- %s: %d signals (%.1f%%)' % (sig, count, pct))
        
        report_lines.append('')
        report_lines.append('### Key Takeaway:')
        if buy_hit_rate < 30:
            report_lines.append('Your BUY predictions are significantly underperforming. Focus on being more conservative and only recommend BUY when you have very high confidence (>0.85) and clear bullish momentum. Consider using WAIT more often.')
        elif overall_trade_hit_rate > 60:
            report_lines.append('Your predictions are performing reasonably well. Continue using the same approach but refine confidence thresholds based on these metrics.')
        else:
            report_lines.append('Your predictions need improvement. Focus on quality over quantity - be more selective with trading signals.')
        
        report_lines.append('')
        report_lines.append('### Most Impactful News:')
        if impactful_news and len(impactful_news) > 0:
            displayed_count = 0
            for idx, item in enumerate(impactful_news, 1):
                formatted = format_news_for_display(item)
                
                title = formatted.get('title')
                if not title or title == 'Untitled':
                    news = item.get('news', {})
                    summary_debug = news.get('summary', '')
                    if isinstance(summary_debug, str) and len(summary_debug) > 10:
                        import re
                        title_match = re.search(r"'title'\s*:\s*'([^']+)'", summary_debug)
                        if title_match:
                            title = title_match.group(1)
                        else:
                            title_match = re.search(r'"title"\s*:\s*"([^"]+)"', summary_debug)
                            if title_match:
                                title = title_match.group(1)
                    
                    if not title or title == 'Untitled':
                        continue
                
                displayed_count += 1
                report_lines.append('')
                report_lines.append('**%d. %s**' % (displayed_count, title))
                
                summary = formatted.get('summary') or ''
                if summary:
                    summary = str(summary).strip()
                    import re
                    summary = re.sub(r'^(Published\s+at|Posted\s+on|Published\s+on|Date:\s*)[^:]*:\s*', '', summary, flags=re.IGNORECASE)
                    summary = re.sub(r'\s*Published\s+at\s*[^:]*:\s*$', '', summary, flags=re.IGNORECASE)
                    summary = summary.strip()
                    if summary:
                        report_lines.append('- Summary: %s' % summary)
                
                timestamp = formatted.get('timestamp')
                if timestamp:
                    if hasattr(timestamp, 'strftime'):
                        report_lines.append('- Timestamp: %s' % timestamp.strftime('%Y-%m-%d %H:%M:%S'))
                    else:
                        report_lines.append('- Timestamp: %s' % str(timestamp))
            
            if displayed_count == 0:
                report_lines.append('- No news items with valid titles found')
        elif impactful_news is not None:
            report_lines.append('- ⚠️ News found via Qdrant search, but no relevant news items available')
        else:
            report_lines.append('- ⚠️ No news items found in Qdrant news collection')
        
        return nl.join(report_lines)
    
    # Main execution logic starts here
    client = None
    try:
        client = qdrant_client_class(host=qdrant_host, port=qdrant_port)
    except Exception as e:
        try:
            qdrant_url = "http://%s:%d" % (qdrant_host, qdrant_port)
            client = qdrant_client_class(url=qdrant_url)
        except Exception as e2:
            return 'Failed to create Qdrant client: %s (also tried URL format: %s)' % (str(e), str(e2))
    
    if not client:
        return 'Failed to create Qdrant client - client is None'
    
    # Test connection by actually using it
    try:
        collections = client.get_collections()
        collection_names = [c.name for c in collections.collections]
        
        if collection_name not in collection_names:
            return 'Signals collection not found in Qdrant'
    except Exception as e:
        qdrant_url_debug = "http://%s:%d" % (qdrant_host, qdrant_port)
        return 'Error connecting to Qdrant at %s: %s' % (qdrant_url_debug, str(e))
    
    try:
        collection_info = client.get_collection(collection_name)
    except Exception as e:
        return 'Error getting collection info: %s' % str(e)
    
    all_points_data = []
    offset = None
    
    try:
        while True:
            result, next_offset = client.scroll(
                collection_name=collection_name,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False
            )
            
            if not result:
                break
            
            for point in result:
                all_points_data.append({
                    'id': point.id,
                    'payload': point.payload or {}
                })
            
            if next_offset is None:
                break
            offset = next_offset
    except Exception as e:
        return 'Error fetching signals from Qdrant: %s' % str(e)
    
    from datetime import datetime
    def parse_timestamp_from_payload(payload):
        """Extract timestamp from payload for sorting"""
        try:
            page_content = payload.get('page_content', '')
            if page_content:
                import ast
                page_dict = ast.literal_eval(page_content)
                result_str = page_dict.get('result', '')
                if result_str:
                    date_match = re.search(r'"date"\s*:\s*"([^"]+)"', result_str)
                    if date_match:
                        ts = date_match.group(1)
                        try:
                            return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S %Z")
                        except:
                            try:
                                return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S GMT")
                            except:
                                pass
        except:
            pass
        return datetime.min
    
    points_with_timestamps = []
    for point in all_points_data:
        payload = point.get('payload', {}) if isinstance(point, dict) else {}
        ts = parse_timestamp_from_payload(payload)
        points_with_timestamps.append((ts, point))
    
    points_with_timestamps.sort(key=lambda x: x[0], reverse=True)
    
    latest_200 = points_with_timestamps[:200]
    all_points_data = [point for _, point in latest_200]
    
    btc_prices = []
    price_data = []
    
    def extract_btc_price_from_page_content(page_content_str):
        """Extract BTC price from nested JSON in page_content"""
        try:
            import ast
            page_dict = ast.literal_eval(page_content_str)
            
            result_str = page_dict.get('result', '')
            if not result_str:
                return None, None, None
            
            signal = None
            confidence = None
            
            signal_patterns = [
                r'\\\\"signal\\\\"\s*:\s*\\\\"([A-Z]+)\\\\"',
                r'\\"signal\\"\s*:\s*\\"([A-Z]+)\\"',
                r'"signal"\s*:\s*"([A-Z]+)"',
                r'signal["\']\s*:\s*["\']([A-Z]+)["\']',
            ]
            
            for pattern in signal_patterns:
                signal_match = re.search(pattern, result_str)
                if signal_match:
                    signal = signal_match.group(1)
                    break
            
            conf_patterns = [
                r'\\\\"confidence\\\\"\s*:\s*([0-9.]+)',
                r'\\"confidence\\"\s*:\s*([0-9.]+)',
                r'"confidence"\s*:\s*([0-9.]+)',
            ]
            
            for pattern in conf_patterns:
                conf_match = re.search(pattern, result_str)
                if conf_match:
                    try:
                        confidence = float(conf_match.group(1))
                        break
                    except:
                        pass
            
            price = None
            timestamp = None
            
            price_match = re.search(r'"price"\s*:\s*"([0-9.]+)"', result_str)
            if price_match:
                try:
                    price = float(price_match.group(1))
                    date_match = re.search(r'"date"\s*:\s*"([^"]+)"', result_str)
                    if date_match:
                        timestamp = date_match.group(1)
                except (ValueError, TypeError):
                    pass
            
            if not price:
                lines = result_str.split(chr(10))
                for line in lines:
                    line = line.strip()
                    if not line or not line.startswith('{'):
                        continue
                    try:
                        data_obj = json.loads(line)
                        if isinstance(data_obj, dict):
                            result = data_obj.get('result', {})
                            if isinstance(result, dict) and 'price' in result:
                                price_str = result.get('price', '')
                                timestamp = data_obj.get('response_headers', {}).get('date', '')
                                try:
                                    price = float(price_str)
                                    break
                                except (ValueError, TypeError):
                                    pass
                    except (json.JSONDecodeError, ValueError):
                        continue
            
            if price and price > 0:
                return price, timestamp, {'signal': signal, 'confidence': confidence}
            
        except Exception as e:
            pass
        
        return None, None, None
    
    for point in all_points_data:
        if isinstance(point, dict):
            payload = point.get('payload', {})
            point_id = point.get('id')
        else:
            payload = point.payload if hasattr(point, 'payload') else {}
            point_id = point.id if hasattr(point, 'id') else None
        
        page_content = payload.get('page_content', '') if payload else ''
        if page_content:
            price, timestamp, analysis = extract_btc_price_from_page_content(page_content)
            
            if price and price > 0:
                btc_prices.append(price)
                price_data.append({
                    'id': point_id,
                    'price': price,
                    'timestamp': timestamp,
                    'signal': analysis.get('signal'),
                    'confidence': analysis.get('confidence'),
                    'page_content': page_content[:200] + '...' if len(page_content) > 200 else page_content
                })
    
    if btc_prices:
        signal_counts = {}
        for item in price_data:
            sig = item.get('signal')
            signal_counts[sig] = signal_counts.get(sig, 0) + 1
        
        from datetime import datetime
        def parse_timestamp(ts):
            if not ts:
                return None
            try:
                return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S %Z")
            except:
                try:
                    return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S GMT")
                except:
                    return None
        
        price_data_with_time = []
        for item in price_data:
            ts = parse_timestamp(item.get('timestamp'))
            if ts:
                price_data_with_time.append((ts, item))
            else:
                price_data_with_time.append((datetime.min, item))
        
        price_data_with_time.sort(key=lambda x: x[0])
        
        if len(price_data_with_time) < 2:
            return '⚠️  Need at least 2 signals with timestamps to calculate hit rate'
        
        buy_signals = []
        sell_signals = []
        wait_signals = []
        
        for i in range(len(price_data_with_time) - 1):
            current_time, current_item = price_data_with_time[i]
            next_time, next_item = price_data_with_time[i + 1]
            
            signal = current_item.get('signal')
            current_price = current_item['price']
            next_price = next_item['price']
            price_change = next_price - current_price
            price_change_pct = (price_change / current_price) * 100
            
            if signal in ['BUY', 'STRONG_BUY']:
                is_correct = price_change > 0
                buy_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence'),
                    'signal_type': signal
                })
            elif signal in ['SELL', 'STRONG_SELL']:
                is_correct = price_change < 0
                sell_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence'),
                    'signal_type': signal
                })
            elif signal == 'WAIT':
                wait_threshold = 0.1
                is_correct = abs(price_change_pct) <= wait_threshold
                wait_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence')
                })
        
        news_list = fetch_relevant_news_using_qdrant_search()
        impactful_news = None
        if news_list:
            impactful_news = correlate_news_with_price_movements(news_list, price_data_with_time)
            if not impactful_news:
                impactful_news = []
        else:
            impactful_news = None
        
        feedback_report = generate_llm_feedback_report(
            price_data_with_time, 
            buy_signals, 
            sell_signals, 
            wait_signals,
            signal_counts,
            impactful_news
        )
        
        return feedback_report
    else:
        return 'No BTC price data found in signals collection'

# Always execute when run in Python Interpreter component
result = inspect_signals()
# Wrap output in Data object for Langflow (Data expects a dictionary)
result_text = result if result else 'No data available'
output = Data(data={'data': result_text})

print(output)
