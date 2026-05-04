import { Router, Response } from 'express';
import { body, param, validationResult } from 'express-validator';
import { Order, OrderItem, Restaurant, User } from '../models';
import { OrderStatus, PaymentMethod, PaymentStatus } from '../models/Order';
import { authenticate, AuthRequest } from '../middleware/auth';
import { v4 as uuidv4 } from 'uuid';

const router = Router();

const generateOrderNumber = (): string => {
  const timestamp = Date.now().toString(36).toUpperCase();
  const random = Math.random().toString(36).substring(2, 6).toUpperCase();
  return `ORD-${timestamp}-${random}`;
};

router.post(
  '/',
  authenticate,
  [
    body('restaurantId').isUUID(),
    body('items').isArray({ min: 1 }),
    body('items.*.menuItemId').isUUID(),
    body('items.*.quantity').isInt({ min: 1 }),
    body('deliveryAddress').trim().notEmpty(),
    body('paymentMethod').isIn(Object.values(PaymentMethod)),
  ],
  async (req: AuthRequest, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const { restaurantId, items, deliveryAddress, deliveryNotes, paymentMethod } = req.body;
      const userId = req.user?.id;

      if (!userId) {
        res.status(401).json({ message: 'Unauthorized' });
        return;
      }

      const restaurant = await Restaurant.findByPk(restaurantId);
      if (!restaurant) {
        res.status(404).json({ message: 'Restaurant not found' });
        return;
      }

      if (!restaurant.isOpen) {
        res.status(400).json({ message: 'Restaurant is currently closed' });
        return;
      }

      let subtotal = 0;
      const orderItems: any[] = [];

      for (const item of items) {
        const menuItem = await MenuItem.findByPk(item.menuItemId);
        if (!menuItem) {
          res.status(400).json({ message: `Menu item ${item.menuItemId} not found` });
          return;
        }
        if (menuItem.restaurantId !== restaurantId) {
          res.status(400).json({ message: 'Menu item does not belong to the restaurant' });
          return;
        }
        const itemTotal = parseFloat(menuItem.price.toString()) * item.quantity;
        subtotal += itemTotal;
        orderItems.push({
          menuItemId: item.menuItemId,
          quantity: item.quantity,
          unitPrice: menuItem.price,
          totalPrice: itemTotal,
        });
      }

      const deliveryFee = parseFloat(restaurant.deliveryFee.toString());
      const serviceFee = subtotal * 0.05;
      const total = subtotal + deliveryFee + serviceFee;

      const order = await Order.create({
        orderNumber: generateOrderNumber(),
        userId,
        restaurantId,
        status: OrderStatus.PENDING,
        subtotal,
        deliveryFee,
        serviceFee,
        discount: 0,
        total,
        deliveryAddress,
        deliveryNotes,
        paymentMethod,
        paymentStatus: PaymentStatus.PENDING,
        placedAt: new Date(),
      });

      for (const item of orderItems) {
        await OrderItem.create({
          orderId: order.id,
          ...item,
        });
      }

      res.status(201).json({
        message: 'Order placed successfully',
        order,
      });
    } catch (error) {
      console.error('Create order error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

router.get('/', authenticate, async (req: AuthRequest, res: Response) => {
  try {
    const userId = req.user?.id;
    if (!userId) {
      res.status(401).json({ message: 'Unauthorized' });
      return;
    }

    const orders = await Order.findAll({
      where: { userId },
      include: [{
        model: OrderItem,
        as: 'items',
      }],
      order: [['createdAt', 'DESC']],
    });

    res.json({ orders });
  } catch (error) {
    console.error('Get orders error:', error);
    res.status(500).json({ message: 'Internal server error' });
  }
});

router.get('/:id', authenticate, async (req: AuthRequest, res: Response) => {
  try {
    const userId = req.user?.id;
    if (!userId) {
      res.status(401).json({ message: 'Unauthorized' });
      return;
    }

    const order = await Order.findOne({
      where: { id: req.params.id, userId },
      include: [{
        model: OrderItem,
        as: 'items',
      }],
    });

    if (!order) {
      res.status(404).json({ message: 'Order not found' });
      return;
    }

    res.json({ order });
  } catch (error) {
    console.error('Get order error:', error);
    res.status(500).json({ message: 'Internal server error' });
  }
});

router.patch(
  '/:id/cancel',
  authenticate,
  [param('id').isUUID()],
  async (req: AuthRequest, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const order = await Order.findOne({
        where: { id: req.params.id, userId: req.user?.id },
      });

      if (!order) {
        res.status(404).json({ message: 'Order not found' });
        return;
      }

      if (order.status !== OrderStatus.PENDING) {
        res.status(400).json({ message: 'Only pending orders can be cancelled' });
        return;
      }

      order.status = OrderStatus.CANCELLED;
      await order.save();

      res.json({ message: 'Order cancelled successfully', order });
    } catch (error) {
      console.error('Cancel order error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

export default router;
