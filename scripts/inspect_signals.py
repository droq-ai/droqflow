#!/usr/bin/env python3
"""
Inspect signals collection in Qdrant to understand data structure
Uses Qdrant Python SDK client
"""
import json
import re
import statistics
import os
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct, Filter, FieldCondition, MatchValue

# Connection settings - use environment variable or default
# When running from host machine: use "localhost"
# When running from docker container: use "qdrant" (docker network hostname)
COLLECTION_NAME = "signals"
NEWS_COLLECTION_NAME = "news"
QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", 6333))

# Initialize Qdrant client
def get_qdrant_client():
    """Get Qdrant client instance"""
    try:
        client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
        return client
    except Exception as e:
        print(f"Failed to connect to Qdrant: {e}")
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
    # Handle both dict format and PointStruct (from SDK)
    if hasattr(news_point, 'payload'):
        # PointStruct from SDK
        payload = news_point.payload or {}
        point_id = news_point.id
    elif isinstance(news_point, dict):
        # Dict format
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
                collection_name=NEWS_COLLECTION_NAME,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False
            )
            
            if not result:
                break
            
            # Convert to dict format for compatibility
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
    
    # Check if news collection exists
    try:
        collections = client.get_collections()
        collection_names = [c.name for c in collections.collections]
        if NEWS_COLLECTION_NAME not in collection_names:
            return []
    except Exception:
        return []
    
    # Get collection info
    collection_info = get_collection_info(NEWS_COLLECTION_NAME)
    if not collection_info:
        return []
    
    # Try to use vector search if we have a query vector
    # For now, fetch all and use keyword-based relevance scoring
    all_news = fetch_all_news_fallback(limit * 2)  # Fetch more to filter
    
    # Score news by relevance to BTC/crypto/trading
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
        text = f"{title} {summary}"
        
        # Calculate relevance score
        relevance_score = sum(2 if keyword in title else 1 for keyword in relevant_keywords if keyword in text)
        
        if relevance_score > 0:
            scored_news.append({
                'point': news_point,
                'relevance_score': relevance_score,
                'news_data': news_data
            })
    
    # Sort by relevance and return top results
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
                # News outside window but has timestamp - keep for fallback
                news_without_time.append((news_time, news_data))
        else:
            # News without parseable timestamp - include anyway for fallback
            news_without_time.append((None, news_data))
    
    # If no news in time window, use news without time as fallback
    if not news_with_time and news_without_time:
        # Use first few news items even without time correlation
        news_with_time = news_without_time[:10]
    
    if not news_with_time:
        return []
    
    # Sort by timestamp, handling None values
    from datetime import datetime
    news_with_time.sort(key=lambda x: x[0] if x[0] is not None else datetime.min)
    impactful_news = []
    
    for news_time, news_data in news_with_time:
        # Skip if news_time is None
        if news_time is None:
            continue
            
        price_movements = []
        for price_time, price_item in price_data_with_time:
            time_diff = (price_time - news_time).total_seconds()
            if 0 <= time_diff <= 7200:  # 2 hours after
                price_movements.append((price_time, price_item))
            elif -1800 <= time_diff < 0:  # 30 min before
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
            
            # Lower threshold to include more news (even small impacts)
            if impact_score > 0.001:  # Lowered from 0.01 to catch smaller movements
                impactful_news.append({
                    'news': news_data,
                    'news_time': news_time,
                    'price_change_pct': price_change_pct,
                    'volatility': volatility,
                    'impact_score': impact_score,
                    'num_price_points': len(price_movements)
                })
    
    # If no news with price movements, try to include news without strict time correlation
    # This helps when news timestamps don't align perfectly
    if not impactful_news and news_with_time:
        # Include top news items even without perfect time correlation
        # Sort by relevance (we can use news time proximity to signal times)
        for news_time, news_data in news_with_time[:5]:
            if news_time is None:
                # News without timestamp - include with default score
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
                # Find closest price point
                closest_price = None
                min_time_diff = float('inf')
                for price_time, price_item in price_data_with_time:
                    time_diff = abs((price_time - news_time).total_seconds())
                    if time_diff < min_time_diff:
                        min_time_diff = time_diff
                        closest_price = price_item
                
                if closest_price and min_time_diff < 86400:  # Within 24 hours
                    impactful_news.append({
                        'news': news_data,
                        'news_time': news_time,
                        'price_change_pct': 0.0,  # Unknown without correlation
                        'volatility': 0.0,
                        'impact_score': 0.5,  # Default score for news without correlation
                        'num_price_points': 1,
                        'note': f'News found but time correlation uncertain (closest signal: {min_time_diff/3600:.1f}h away)'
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
    
    # Try to get from news dict directly first
    title = news.get('title')
    summary = news.get('summary')
    timestamp = news.get('timestamp')
    
    # Always try to parse summary if it looks like a list/dict structure
    if summary:
        summary_str = str(summary).strip()
        
        # Handle truncated summaries (ending with ...)
        if summary_str.endswith('...'):
            # Try to find the closing bracket/brace before the ...
            # Look for the last complete structure
            for end_char in [']', '}']:
                last_pos = summary_str.rfind(end_char, 0, -3)  # Before the ...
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
                        # Extract title from the list item (only if not already set or is 'Untitled')
                        if not title or title == 'Untitled':
                            title = first_item.get('title') or first_item.get('headline')
                        # Extract published date as timestamp
                        if not timestamp:
                            timestamp = first_item.get('published') or first_item.get('timestamp') or first_item.get('date')
                        # Extract actual summary text ONLY (description, text, or summary field)
                        # This is the key - we want ONLY the text content, not the structure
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
                # Try JSON parsing as fallback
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
    
    # Use news_time if available
    if news_time:
        timestamp = news_time
    
    return {
        'title': title,
        'summary': summary or '',
        'timestamp': timestamp
    }

def generate_llm_feedback_report(price_data_with_time, buy_signals, sell_signals, wait_signals, signal_counts, impactful_news=None):
    """Generate a concise feedback report for LLM agent to improve predictions"""
    
    # Calculate key metrics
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
    
    # Group by signal type for statistical analysis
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
    
    # Build feedback report
    report = f"""## Historical Performance Feedback (Last 30 Minutes - {sum(signal_counts.values())} Signals)

### Performance Summary:
- **Overall Trading Accuracy (BUY+SELL): {overall_trade_hit_rate:.1f}%**
- **BUY Signals: {buy_total} total, {buy_correct} correct ({buy_hit_rate:.1f}% hit rate)**
- **SELL Signals: {sell_total} total, {sell_correct} correct ({sell_hit_rate:.1f}% hit rate)**
- **WAIT Signals: {wait_total} total, {wait_correct} correct ({wait_hit_rate:.1f}% hit rate)**

### Critical Issues Identified:"""
    
    # Add critical insights
    if buy_total > 0 and buy_hit_rate < 50:
        avg_buy_change_val = statistics.mean([s['price_change_pct'] for s in buy_signals]) if buy_signals else 0
        report += f"\n- **BUY signals are UNDERPERFORMING**: Only {buy_hit_rate:.1f}% accuracy"
        report += f"\n  - Average price change after BUY signals: {avg_buy_change_val:.4f}% (expected positive)"
        if avg_buy_change_val < 0:
            report += f"\n  - ⚠️ BUY signals are actually leading to NEGATIVE price changes on average"
        report += f"\n  - Recommendation: Be MUCH more conservative with BUY signals"
        report += f"\n  - Only recommend BUY when confidence > 0.85 and strong bullish indicators present"
    
    if sell_total > 0 and sell_hit_rate < 50:
        avg_sell_change_val = statistics.mean([s['price_change_pct'] for s in sell_signals]) if sell_signals else 0
        # Check if there are STRONG_SELL signals
        strong_sell_count = sum(1 for s in sell_signals if s.get('signal_type') == 'STRONG_SELL')
        signal_label = "SELL/STRONG_SELL" if strong_sell_count > 0 else "SELL"
        
        report += f"\n- **{signal_label} signals: {sell_hit_rate:.1f}% accuracy**"
        report += f"\n  - Average price change: {avg_sell_change_val:.4f}% (expected negative)"
        if avg_sell_change_val > 0:
            report += f"\n  - ⚠️ CRITICAL: {signal_label} signals are actually leading to POSITIVE price changes on average"
    
    if wait_total > 0:
        avg_wait_change_val = statistics.mean([s['price_change_pct'] for s in wait_signals]) if wait_signals else 0
        if wait_hit_rate > 80:
            report += f"\n- **WAIT signals are performing WELL**: {wait_hit_rate:.1f}% accuracy"
            report += f"\n  - This suggests your cautious approach is working"
            report += f"\n  - Continue using WAIT when market conditions are uncertain"
    
    # Statistical insights by signal type
    report += f"\n\n### Statistical Analysis by Signal Type:"
    
    for signal_type, changes in signal_groups.items():
        if not changes:
            continue
        
        price_changes_pct = [c['price_change_pct'] for c in changes]
        mean_change = statistics.mean(price_changes_pct)
        positive_pct = sum(1 for pct in price_changes_pct if pct > 0) / len(price_changes_pct) * 100
        negative_pct = sum(1 for pct in price_changes_pct if pct < 0) / len(price_changes_pct) * 100
        
        report += f"\n\n**{signal_type}** ({len(changes)} signals):"
        report += f"\n- Mean price change: {mean_change:.4f}%"
        
        if signal_type in ['BUY', 'STRONG_BUY']:
            if mean_change < 0:
                report += f"\n- ⚠️ CRITICAL: {signal_type} signals result in NEGATIVE price changes on average"
                report += f"\n- Only {positive_pct:.1f}% of {signal_type} signals led to price increases"
            else:
                report += f"\n- ✓ {positive_pct:.1f}% of signals led to price increases"
        elif signal_type in ['SELL', 'STRONG_SELL']:
            if mean_change > 0:
                report += f"\n- ⚠️ CRITICAL: {signal_type} signals result in POSITIVE price changes on average"
                report += f"\n- Only {negative_pct:.1f}% of {signal_type} signals led to price decreases"
            else:
                report += f"\n- ✓ {negative_pct:.1f}% of signals led to price decreases"
        else:  # WAIT
            if abs(mean_change) < 0.1:
                report += f"\n- ✓ WAIT signals correctly predict minimal price movement"
            else:
                report += f"\n- Price movement after WAIT: {mean_change:.4f}% (should be ~0%)"
    
    # Actionable recommendations
    report += f"\n\n### Actionable Recommendations for Next Analysis:"
    
    if buy_total > 0 and buy_hit_rate < 30:
        report += f"\n1. **URGENT**: BUY signals have only {buy_hit_rate:.1f}% accuracy - this is CRITICAL"
        report += f"\n   - Increase confidence threshold for BUY to >0.85"
        report += f"\n   - Require multiple strong bullish indicators before recommending BUY"
        report += f"\n   - Consider using WAIT more often instead of BUY when uncertain"
    
    if wait_total > buy_total:
        report += f"\n2. You're using WAIT ({wait_total}) more than BUY ({buy_total}) - this is good given current performance"
        report += f"\n   - Continue being conservative"
        report += f"\n   - WAIT accuracy is {wait_hit_rate:.1f}% - trust your cautious instincts"
    
    if overall_trade_hit_rate < 30:
        report += f"\n3. **Overall trading accuracy is LOW ({overall_trade_hit_rate:.1f}%)**"
        report += f"\n   - Focus on improving signal quality over quantity"
        report += f"\n   - Analyze what made the {buy_correct + sell_correct} successful signals different"
        report += f"\n   - Look for patterns in successful vs failed predictions"
    
    # Signal distribution insights
    total_signals = sum(signal_counts.values())
    report += f"\n\n### Signal Distribution (Last 30 Minutes):"
    for sig, count in sorted(signal_counts.items(), key=lambda x: x[1], reverse=True):
        pct = (count / total_signals * 100) if total_signals > 0 else 0
        report += f"\n- {sig}: {count} signals ({pct:.1f}%)"
    
    report += f"\n\n### Key Takeaway:"
    if buy_hit_rate < 30:
        report += f"\nYour BUY predictions are significantly underperforming. Focus on being more conservative and only recommend BUY when you have very high confidence (>0.85) and clear bullish momentum. Consider using WAIT more often."
    elif overall_trade_hit_rate > 60:
        report += f"\nYour predictions are performing reasonably well. Continue using the same approach but refine confidence thresholds based on these metrics."
    else:
        report += f"\nYour predictions need improvement. Focus on quality over quantity - be more selective with trading signals."
    
    # Add most impactful news
    report += f"\n\n### Most Impactful News:"
    if impactful_news and len(impactful_news) > 0:
        displayed_count = 0
        for idx, item in enumerate(impactful_news, 1):
            # Format the news item
            formatted = format_news_for_display(item)
            
            # Skip if no title
            title = formatted.get('title')
            if not title or title == 'Untitled':
                # Debug: try to see what we have
                news = item.get('news', {})
                summary_debug = news.get('summary', '')
                # If we still don't have a title, try one more time with the raw summary
                if isinstance(summary_debug, str) and len(summary_debug) > 10:
                    # Try to extract title using regex as last resort
                    import re
                    title_match = re.search(r"'title'\s*:\s*'([^']+)'", summary_debug)
                    if title_match:
                        title = title_match.group(1)
                    else:
                        # Try with double quotes
                        title_match = re.search(r'"title"\s*:\s*"([^"]+)"', summary_debug)
                        if title_match:
                            title = title_match.group(1)
                
                if not title or title == 'Untitled':
                    continue
            
            displayed_count += 1
            report += f"\n\n**{displayed_count}. {title}**"
            
            # Show summary (full text, no truncation)
            summary = formatted.get('summary') or ''
            if summary:
                summary = str(summary).strip()
                # Only remove "published at" patterns if they appear at the start or end
                import re
                summary = re.sub(r'^(Published\s+at|Posted\s+on|Published\s+on|Date:\s*)[^:]*:\s*', '', summary, flags=re.IGNORECASE)
                summary = re.sub(r'\s*Published\s+at\s*[^:]*:\s*$', '', summary, flags=re.IGNORECASE)
                summary = summary.strip()
                # Show full summary as is (no truncation)
                if summary:
                    report += f"\n- Summary: {summary}"
            
            # Show timestamp
            timestamp = formatted.get('timestamp')
            if timestamp:
                if hasattr(timestamp, 'strftime'):
                    # It's a datetime object
                    report += f"\n- Timestamp: {timestamp.strftime('%Y-%m-%d %H:%M:%S')}"
                else:
                    # It's a string
                    report += f"\n- Timestamp: {str(timestamp)}"
        
        if displayed_count == 0:
            report += f"\n- No news items with valid titles found"
    elif impactful_news is not None:
        report += f"\n- ⚠️ News found via Qdrant search, but no relevant news items available"
    else:
        report += f"\n- ⚠️ No news items found in Qdrant 'news' collection"
    
    return report

def inspect_signals():
    """Inspect the signals collection structure"""
    client = get_qdrant_client()
    if not client:
        return
    
    # Check collections
    try:
        collections = client.get_collections()
        collection_names = [c.name for c in collections.collections]
        
        if COLLECTION_NAME not in collection_names:
            return
    except Exception:
        return
    
    # Get collection info (silently)
    try:
        collection_info = client.get_collection(COLLECTION_NAME)
    except Exception:
        return
    
    # First, get all points to sort by timestamp
    all_points_data = []
    offset = None
    
    try:
        while True:
            result, next_offset = client.scroll(
                collection_name=COLLECTION_NAME,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False
            )
            
            if not result:
                break
            
            # Convert to dict format for compatibility
            for point in result:
                all_points_data.append({
                    'id': point.id,
                    'payload': point.payload or {}
                })
            
            if next_offset is None:
                break
            offset = next_offset
    except Exception:
        return
    
    # Extract timestamps and sort to get latest 200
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
    
    # Sort by timestamp (newest first) and take latest 200
    points_with_timestamps = []
    for point in all_points_data:
        payload = point.get('payload', {}) if isinstance(point, dict) else {}
        ts = parse_timestamp_from_payload(payload)
        points_with_timestamps.append((ts, point))
    
    # Sort by timestamp descending (newest first)
    points_with_timestamps.sort(key=lambda x: x[0], reverse=True)
    
    # Take latest 200
    latest_200 = points_with_timestamps[:200]
    all_points_data = [point for _, point in latest_200]
    
    # Analyze BTC prices - parse nested JSON structure
    btc_prices = []
    price_data = []
    
    def extract_btc_price_from_page_content(page_content_str):
        """Extract BTC price from nested JSON in page_content"""
        try:
            # page_content is a string representation of a dict
            # First, parse it as Python literal
            import ast
            page_dict = ast.literal_eval(page_content_str)
            
            # Get the 'result' field which contains JSON string
            result_str = page_dict.get('result', '')
            if not result_str:
                return None, None, None
            
            # The result string contains multiple JSON objects
            # First, try to extract the analysis JSON from the text field
            signal = None
            confidence = None
            
            # The structure has escaped JSON, so we need to handle that
            # Look for signal in the text field - it's in a markdown code block with escaped JSON
            # The pattern in the data is: \\"signal\\": \\"WAIT\\"
            # Try multiple regex patterns to match the escaped JSON
            signal_patterns = [
                r'\\\\"signal\\\\"\s*:\s*\\\\"([A-Z]+)\\\\"',  # Double escaped
                r'\\"signal\\"\s*:\s*\\"([A-Z]+)\\"',  # Single escaped
                r'"signal"\s*:\s*"([A-Z]+)"',  # Not escaped
                r'signal["\']\s*:\s*["\']([A-Z]+)["\']',  # Alternative quotes
            ]
            
            for pattern in signal_patterns:
                signal_match = re.search(pattern, result_str)
                if signal_match:
                    signal = signal_match.group(1)
                    break
            
            # Find confidence with similar patterns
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
            
            # Now find the Binance API response with price
            # The result string has multiple JSON objects, find the one with price
            price = None
            timestamp = None
            
            # Try to find price using regex first (more reliable)
            price_match = re.search(r'"price"\s*:\s*"([0-9.]+)"', result_str)
            if price_match:
                try:
                    price = float(price_match.group(1))
                    # Find timestamp
                    date_match = re.search(r'"date"\s*:\s*"([^"]+)"', result_str)
                    if date_match:
                        timestamp = date_match.group(1)
                except (ValueError, TypeError):
                    pass
            
            # If regex didn't work, try parsing JSON objects
            if not price:
                # Split by lines and try to parse each as JSON
                lines = result_str.split('\n')
                for line in lines:
                    line = line.strip()
                    if not line or line.startswith('{') == False:
                        continue
                    try:
                        data_obj = json.loads(line)
                        if isinstance(data_obj, dict):
                            # Check if it has the result with price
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
            # Silently fail and try next method
            pass
        
        return None, None, None
    
    for point in all_points_data:
        # Handle both dict and PointStruct formats
        if isinstance(point, dict):
            payload = point.get('payload', {})
            point_id = point.get('id')
        else:
            payload = point.payload if hasattr(point, 'payload') else {}
            point_id = point.id if hasattr(point, 'id') else None
        
        # Extract from page_content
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
        # Calculate hit rate: Compare BUY/SELL signals with actual price changes
        # Collect signal counts for feedback report
        signal_counts = {}
        for item in price_data:
            sig = item.get('signal')
            signal_counts[sig] = signal_counts.get(sig, 0) + 1
        
        # Sort by timestamp to compare sequential prices
        from datetime import datetime
        def parse_timestamp(ts):
            if not ts:
                return None
            try:
                # Parse "Mon, 08 Dec 2025 12:06:08 GMT"
                return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S %Z")
            except:
                try:
                    # Try alternative format
                    return datetime.strptime(ts, "%a, %d %b %Y %H:%M:%S GMT")
                except:
                    return None
        
        # Sort price_data by timestamp
        price_data_with_time = []
        for item in price_data:
            ts = parse_timestamp(item.get('timestamp'))
            if ts:
                price_data_with_time.append((ts, item))
            else:
                # If no timestamp, use price as fallback (not ideal but better than nothing)
                price_data_with_time.append((datetime.min, item))
        
        price_data_with_time.sort(key=lambda x: x[0])
        
        if len(price_data_with_time) < 2:
            print("\n⚠️  Need at least 2 signals with timestamps to calculate hit rate")
            return
        
        # Analyze BUY/SELL accuracy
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
                # BUY/STRONG_BUY is correct if price went up
                is_correct = price_change > 0
                buy_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence'),
                    'signal_type': signal
                })
            elif signal in ['SELL', 'STRONG_SELL']:
                # SELL/STRONG_SELL is correct if price went down
                is_correct = price_change < 0
                sell_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence'),
                    'signal_type': signal
                })
            elif signal == 'WAIT':
                # WAIT is correct if price change is minimal (no significant movement)
                # Define "minimal" as within ±0.1% (you can adjust this threshold)
                wait_threshold = 0.1  # 0.1% threshold for WAIT correctness
                is_correct = abs(price_change_pct) <= wait_threshold
                wait_signals.append({
                    'correct': is_correct,
                    'price_change_pct': price_change_pct,
                    'confidence': current_item.get('confidence')
                })
        
        # Fetch and correlate news with price movements using Qdrant vector search
        news_list = fetch_relevant_news_using_qdrant_search()
        impactful_news = None
        if news_list:
            impactful_news = correlate_news_with_price_movements(news_list, price_data_with_time)
            if not impactful_news:
                impactful_news = []
        else:
            impactful_news = None
        
        # Generate LLM Feedback Report (all detailed stats are in the report)
        feedback_report = generate_llm_feedback_report(
            price_data_with_time, 
            buy_signals, 
            sell_signals, 
            wait_signals,
            signal_counts,
            impactful_news
        )
        
        # Output only the LLM feedback report (clean, actionable context)
        print(feedback_report)
    else:
        pass  # Silently fail if no data

if __name__ == "__main__":
    inspect_signals()
